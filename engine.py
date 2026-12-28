"""Generative image upscaler for 6 GB GTX 16xx cards.

Stable Diffusion 2.1 with PiSA-SR draws every overlapping tile in one step. Heads are drawn once more, enlarged straight
from the source; then a photo model (Realistic Vision 5.1 with ControlNet Tile) gives them real skin and hair. Weights are stored in fp16 and the maths is done in fp32: these
cards give NaN in fp16.
"""

import math, argparse, os, subprocess, time, types

os.environ.setdefault("HF_HUB_OFFLINE", "1")
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image
from safetensors import safe_open
from safetensors.torch import load_file

ROOT = os.path.dirname(os.path.abspath(__file__))
M = os.path.join(ROOT, "models")
DEV = "cuda"
T, STRIDE, CLOSE = 64, 56, 48  # latent tile (512 px), its step, and the closer step of the careful way


def _f(p):
    return None if p is None else p.float()

def _conv(m, x):
    return F.conv2d(x.float(), m.weight.float(), _f(m.bias), m.stride, m.padding, m.dilation, m.groups).to(x.dtype)

def _lin(m, x):
    return F.linear(x.float(), m.weight.float(), _f(m.bias)).to(x.dtype)

def _gn(m, x):
    return F.group_norm(x.float(), m.num_groups, _f(m.weight), _f(m.bias), m.eps).to(x.dtype)

def _ln(m, x):
    return F.layer_norm(x.float(), m.normalized_shape, _f(m.weight), _f(m.bias), m.eps).to(x.dtype)

def fp32_compute(net):
    for m in net.modules():
        for kind, fn in ((nn.Conv2d, _conv), (nn.Linear, _lin), (nn.GroupNorm, _gn), (nn.LayerNorm, _ln)):
            if isinstance(m, kind):
                m.forward = types.MethodType(fn, m)
    return net


# ---------- helpers ----------
def starts(n, t, s):
    if n <= t:
        return [0]
    k = -(-(n - t) // s)
    return [round(i * (n - t) / k) for i in range(k + 1)]

def window(t, device, floor=0.02):
    r = torch.arange(t, device=device, dtype=torch.float32)
    w = torch.sin((r + 0.5) / t * torch.pi) ** 2 + floor
    return (w[:, None] * w[None])[None, None]

def to_t(img):
    return torch.from_numpy(np.array(img.convert("RGB"))).permute(2, 0, 1)[None].float() / 255

def gauss(x, s):
    n = int(3 * s) | 1
    k = torch.exp(-(torch.arange(-n, n + 1).float() / s) ** 2 / 2)
    k = (k / k.sum()).view(1, 1, 1, -1).repeat(x.shape[1], 1, 1, 1)
    x = F.conv2d(F.pad(x, (n, n, 0, 0), mode="replicate"), k, groups=x.shape[1])
    return F.conv2d(F.pad(x, (0, 0, n, n), mode="replicate"), k.transpose(2, 3), groups=x.shape[1])


def true_tones(out, plain, k, near):
    """Light and colour come from the source, down to about 'near' of its pixels; only what is finer stays as drawn.
    k: how many times bigger the picture is than the source."""
    grey = torch.tensor([0.299, 0.587, 0.114]).view(1, 3, 1, 1)
    a, b = (out * grey).sum(1, keepdim=True), (plain * grey).sum(1, keepdim=True)
    light = a + gauss(b - a, near * k)
    return (light + (out - a) + gauss((plain - b) - (out - a), near * 2 / 3 * k)).clamp(0, 1)


def keep_calm(out, plain, img):
    """An empty sky has nothing to add to: there the plain enlargement is right, and hides the edges of the tiles."""
    box = lambda t, k: F.avg_pool2d(F.pad(t, (k // 2,) * 4, mode="replicate"), k, 1)
    src = to_t(img)
    busy = box((src - box(src, 9)).abs().mean(1, keepdim=True), 9)
    busy = -F.max_pool2d(-F.max_pool2d(busy, 9, 1, 4), 3, 1, 1)  # a little way out from every leaf and wall
    m = box(((busy - 0.0035) / 0.0035).clamp(0, 1), 9)
    m = F.interpolate(m, size=out.shape[-2:], mode="bilinear")
    # smoothed, with a grain finer than one step of colour: otherwise the source's own steps show as bands in print
    even = gauss(plain, 3 * out.shape[-1] / img.width) + (torch.rand(plain.shape, generator=torch.Generator().manual_seed(1)) - 0.5) / 255
    return even * (1 - m) + out * m


def calm_skin(out, img, heads):
    """Arms, hands and legs: a faint fold of the source must not become a scar. What was drawn finer than the source stays,
    but only as strong as pores are. Skin is what has the colour of this person's face, near it, and is even in the source."""
    if not heads:
        return out
    k, src = out.width / img.width, to_t(img)
    box = lambda t, n: F.avg_pool2d(F.pad(t, (n // 2,) * 4, mode="replicate"), n, 1)
    tint = lambda t: t / (t.sum(1, keepdim=True) + 0.05)
    grey = torch.tensor([0.299, 0.587, 0.114]).view(1, 3, 1, 1)
    soft, light = box(src, 5), (box(src, 5) * grey).sum(1, keepdim=True)
    even = 1 - ((box((src - box(src, 7)).abs().mean(1, keepdim=True), 7) - 0.014) / 0.012).clamp(0, 1)
    skin = torch.zeros_like(light)
    for _, x, y, w, h in heads:
        a, b = round(x + 0.3 * w), round(y + 0.35 * h)
        face = soft[..., b:max(b + 2, round(y + 0.75 * h)), a:max(a + 2, round(x + 0.7 * w))].flatten(2)
        if face.shape[-1] < 4:
            continue
        face = face[..., face.sum(1)[0] >= face.sum(1)[0].median()]
        tone = tint(face.median(2, keepdim=True)[0].unsqueeze(-1))
        if tone[0, 0] - tone[0, 2] < 0.06:  # not a face we can see: the back of a head, or a grey picture
            continue
        near = ((tint(soft) - tone).norm(dim=1, keepdim=True))
        s = (1 - (near - 0.045) / 0.03).clamp(0, 1) * ((light - 0.12) / 0.1).clamp(0, 1)
        x0, x1, y0, y1 = max(0, int(x - 3 * w)), int(x + 4 * w), max(0, int(y - h)), int(y + 8 * h)
        body = torch.zeros_like(s); body[..., y0:y1, x0:x1] = 1
        skin = torch.maximum(skin, s * body)
    m = skin * even
    m = box(-F.max_pool2d(-m, 3, 1, 1), 3)
    if m.max() < 0.05:
        return out
    rows = (m[0, 0] > 0.02).nonzero(); (y0, x0), (y1, x1) = rows.min(0)[0].tolist(), rows.max(0)[0].tolist()
    P = 12
    x0, y0, x1, y1 = max(0, x0 - P), max(0, y0 - P), min(img.width, x1 + P), min(img.height, y1 + P)
    big = tuple(round(v * k) for v in (x0, y0, x1, y1))
    a = to_t(out.crop(big))
    plain = to_t(img.crop((x0, y0, x1, y1)).resize((a.shape[-1], a.shape[-2]), Image.BICUBIC))
    m = F.interpolate(m[..., y0:y1, x0:x1], size=a.shape[-2:], mode="bilinear")
    fine = lambda t: (lambda g: g - gauss(g, 5 * k))((t * grey).sum(1, keepdim=True))
    more = fine(a) - fine(plain)
    top = 0.011
    res = out.copy()
    a = (a - m * (more - top * torch.tanh(more / top))).clamp(0, 1)
    res.paste(Image.fromarray((a[0].permute(1, 2, 0).numpy() * 255).round().astype(np.uint8)), big[:2])
    return res


def heat():
    """Temperature of the card, or 0 if it does not say."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5, creationflags=0x08000000)
        return float(r.stdout.split()[0])
    except Exception:
        return 0.0


class Engine:
    def __init__(self, log=print):
        self.log = log
        # what is being drawn right now, as fractions of the whole picture (for the window)
        self.phase, self.tile, self.frame, self.resting, self._looked = "whole", None, (0, 0, 1, 1), False, 0.0
        self._load()

    def _rest(self, alive=None):
        """A short pause whenever the card gets hot, so that long jobs do not keep it at its limit."""
        if time.time() - self._looked < 3:
            return
        if heat() >= HOT:
            self.resting, t0 = True, time.time()
            while time.time() - t0 < 60 and heat() > COOL:
                if alive:
                    alive()  # lets the user stop the job during a pause
                time.sleep(1)
            self.resting = False
            self.log(f"card was hot, rested {time.time() - t0:.0f}s")
        self._looked = time.time()

    def _load(self):
        """Stable Diffusion 2.1 with PiSA-SR: made for enlarging, and draws a tile in one step."""
        from diffusers import AutoencoderKL, UNet2DConditionModel
        d = os.path.join(M, "pisa")
        net = UNet2DConditionModel.from_config(UNet2DConditionModel.load_config(d)).to(torch.float16)
        net.load_state_dict(load_file(os.path.join(d, "diffusion_pytorch_model.safetensors")))
        self.net = fp32_compute(net.eval())
        part, mods = load_file(os.path.join(d, "detail.safetensors")), dict(net.named_modules())
        names = sorted({k[:-2] for k in part})
        self._detail = [(n, mods[n], part[n + ".A"], part[n + ".B"]) for n in names]
        self._strength = 0.0
        self.empty = load_file(os.path.join(d, "empty.safetensors"))["empty"]
        self.vae = AutoencoderKL.from_pretrained(os.path.join(d, "vae"), torch_dtype=torch.float32).eval()
        self.photo_net = None

    def _load_photo(self):
        """Only when a picture has heads: it is another 3 GB of memory."""
        from diffusers import ControlNetModel, UNet2DConditionModel
        from transformers import CLIPTextConfig, CLIPTextModel, CLIPTokenizer
        d = os.path.join(M, "rv51")
        ckpt = os.path.join(d, "rv51_fp16.safetensors")
        te, pre, sd = CLIPTextModel(CLIPTextConfig.from_pretrained(os.path.join(d, "text_encoder"))).eval(), "cond_stage_model.transformer.", {}
        with safe_open(ckpt, "pt") as f:
            for k in f.keys():
                if k.startswith(pre):
                    sd[k[len(pre):]] = f.get_tensor(k).float()
        miss = [k for k in te.load_state_dict(sd, strict=False).missing_keys if "position_ids" not in k]
        assert not miss, f"text encoder weights missing: {miss[:3]}"
        tok = CLIPTokenizer.from_pretrained(os.path.join(d, "tokenizer"))
        ask = lambda t: te(tok(t, padding="max_length", max_length=77, truncation=True, return_tensors="pt").input_ids)[0].half()
        with torch.no_grad():
            self._words = {k: ask(v) for k, v in WORDS.items()}
        unet = UNet2DConditionModel.from_single_file(ckpt, config=d, subfolder="unet", torch_dtype=torch.float16, local_files_only=True)
        cn = ControlNetModel.from_config(ControlNetModel.load_config(os.path.join(M, "tile")))
        cn.load_state_dict(load_file(os.path.join(M, "tile", "tile_fp16.safetensors")))
        self.photo_net = [fp32_compute(unet.eval()), fp32_compute(cn.eval().to(torch.float16))]

    def rest_all(self):
        """Leaves the card, and most of the memory, to another program."""
        import gc
        self.net.to("cpu"); self.photo_net = None
        gc.collect(); torch.cuda.empty_cache()

    def _set_strength(self, v):
        if v == self._strength:
            return
        with safe_open(os.path.join(M, "pisa", "diffusion_pytorch_model.safetensors"), "pt") as f:
            for n, m, a, b in self._detail:  # always from the stored weights, so nothing drifts
                w, a, b = f.get_tensor(n + ".weight"), a.float(), b.float()
                d = b @ a if a.ndim == 2 else F.conv2d(a.permute(1, 0, 2, 3), b).permute(1, 0, 2, 3)
                m.weight.data.copy_(w.float() + v * d.reshape(w.shape))
        self._strength = v

    @torch.no_grad()
    def draw(self, img, scale, strength=1.0, step=STRIDE, progress=None, near=2.2):
        t0 = time.time()
        W, H = round(img.width * scale), round(img.height * scale)
        PW, PH = max(512, -(-W // 8) * 8), max(512, -(-H // 8) * 8)
        x = F.pad(to_t(img.resize((W, H), Image.BICUBIC)), (0, PW - W, 0, PH - H), mode="replicate")
        self._set_strength(strength)

        def shown(lo, hi):
            def f(i, n, y, z):
                self.tile = (z * 8 / PW, y * 8 / PH, T * 8 / PW, T * 8 / PH)
                say = lambda: progress and progress(lo + (hi - lo) * i / n, time.time() - t0)
                say()
                self._rest(say)
            return f
        lat = self._vae(x, False, shown(0, 0.25)).to(DEV)
        self.net.to(DEV)
        emb, t = self.empty.to(DEV).half(), torch.tensor([1], device=DEV)
        w, acc, wt = window(T, DEV), torch.zeros_like(lat), torch.zeros_like(lat[:, :1])
        spots, said = [(y, z) for y in starts(PH // 8, T, step) for z in starts(PW // 8, T, step)], shown(0.25, 0.65)
        for i, (y, z) in enumerate(spots):
            e = self.net(lat[..., y:y + T, z:z + T].half(), t, encoder_hidden_states=emb).sample.float()
            if e.isnan().any():
                raise RuntimeError("NaN from the model (black image)")
            acc[..., y:y + T, z:z + T] += e * w
            wt[..., y:y + T, z:z + T] += w
            said(i + 1, len(spots), y, z)
        lat = (lat - acc / wt).cpu()
        out = (self._vae(lat, True, shown(0.65, 1)) / 2 + 0.5).clamp(0, 1)
        out = keep_calm(true_tones(out, x, scale, near)[..., :H, :W], x[..., :H, :W], img)
        self.log(f"drawn {img.width}x{img.height} -> {W}x{H}, {len(spots)} tiles, {time.time() - t0:.0f}s, peak {torch.cuda.max_memory_allocated() / 2**30:.2f} GB")
        return Image.fromarray((out[0].permute(1, 2, 0).numpy() * 255).round().astype(np.uint8))

    def _vae(self, x, decode, shown=None):
        vae = self.vae.to(DEV)
        ti, up, ch = (T, 8, 3) if decode else (T * 8, 1, 4)
        H, W = x.shape[-2:]
        to = ti * up if decode else T
        sc = (lambda v: v * 8) if decode else (lambda v: v // 8)
        out = torch.zeros(1, ch, sc(H), sc(W)); wt = torch.zeros(1, 1, sc(H), sc(W)); w = window(to, "cpu")
        st = STRIDE if decode else STRIDE * 8
        snap = 1 if decode else 8
        spots = [(y * snap, z * snap) for y in starts(H // snap, ti // snap, st // snap) for z in starts(W // snap, ti // snap, st // snap)]
        for i, (y0, z0) in enumerate(spots):
            if shown:
                shown(i, len(spots), y0 if decode else y0 // 8, z0 if decode else z0 // 8)
            p = x[..., y0:y0 + ti, z0:z0 + ti].to(DEV)
            o = (vae.decode(p / 0.18215).sample if decode else vae.encode(p * 2 - 1).latent_dist.mean * 0.18215).cpu()
            a, b = sc(y0), sc(z0)
            out[..., a:a + to, b:b + to] += o * w
            wt[..., a:a + to, b:b + to] += w
        vae.to("cpu"); torch.cuda.empty_cache()
        return out / wt

    @torch.no_grad()
    def photo(self, img, kind, detail=0.25, seed=1, progress=None):
        """Redraws a finished head lightly: the shape stays, skin, beard and hair become those of a photograph."""
        from diffusers import DPMSolverMultistepScheduler
        t0 = time.time()
        if self.photo_net is None:
            self._load_photo()
        unet, cn = self.photo_net
        plain = to_t(img)
        PH, PW = plain.shape[-2:]
        first = self._vae(plain, False).to(DEV)
        self.net.to("cpu"); torch.cuda.empty_cache()  # 6 GB cannot hold both models
        unet.to(DEV); cn.to(DEV)
        T, STRIDE = (96, 96) if PH == PW == 768 else (64, 56)
        sch = DPMSolverMultistepScheduler(beta_start=0.00085, beta_end=0.012, beta_schedule="scaled_linear", num_train_timesteps=1000,
                                          steps_offset=1, use_karras_sigmas=True, algorithm_type="dpmsolver++")
        sch.set_timesteps(28, device=DEV)
        # karras spacing is not even in t, so cut by timestep and not by index
        at = next(i for i, t in enumerate(sch.timesteps) if int(t) <= detail * 1000)
        sch.set_begin_index(at)
        ts, w = sch.timesteps[at:], window(T, DEV)
        lat = sch.add_noise(first, torch.randn(first.shape, generator=torch.Generator().manual_seed(seed)).to(DEV), ts[:1])
        words = [self._words[k].to(DEV) for k in (kind, "avoid")]
        spots, done = [(y, z) for y in starts(PH // 8, T, STRIDE) for z in starts(PW // 8, T, STRIDE)], 0
        for t in ts:
            acc, wt = torch.zeros_like(lat), torch.zeros_like(lat[:, :1])
            for y, z in spots:
                x, c = lat[..., y:y + T, z:z + T].half(), plain[..., y * 8:(y + T) * 8, z * 8:(z + T) * 8].to(DEV).half()
                e = []
                for emb in words:
                    d, m = cn(x, t, encoder_hidden_states=emb, controlnet_cond=c, conditioning_scale=1.0, return_dict=False)
                    e.append(unet(x, t, encoder_hidden_states=emb, down_block_additional_residuals=d, mid_block_additional_residual=m).sample.float())
                e = e[1] + 5 * (e[0] - e[1])
                if e.isnan().any():
                    raise RuntimeError("NaN from the model (black image)")
                acc[..., y:y + T, z:z + T] += e * w
                wt[..., y:y + T, z:z + T] += w
                done += 1
                self.tile = (z * 8 / PW, y * 8 / PH, T * 8 / PW, T * 8 / PH)
                say = lambda: progress and progress(done / len(ts) / len(spots), time.time() - t0)
                say()
                self._rest(say)
            lat = sch.step(acc / wt, t, lat, return_dict=False)[0]
        unet.to("cpu"); cn.to("cpu"); torch.cuda.empty_cache()
        out = self._vae(lat.cpu(), True) / 2 + 0.5
        out = (out - gauss(out, 8) + gauss(plain, 8)).clamp(0, 1)  # light and colour stay
        self.log(f"photo {PW}x{PH}, {len(spots)} tiles x {len(ts)}, {time.time() - t0:.0f}s, peak {torch.cuda.max_memory_allocated() / 2**30:.2f} GB")
        return Image.fromarray((out[0].permute(1, 2, 0).numpy() * 255).round().astype(np.uint8))

    def refine(self, out, img, regions, strength=1.0, progress=None):
        """Draws heads enlarged straight from the source, makes photographs of them, and shrinks them into the finished picture.
        Small heads must not start from the finished picture: they are already ruined there."""
        k = out.width / img.width
        for i, (kind, x, y, w, h) in enumerate(regions):
            side, x0, y0 = square(img, x, y, w, h)
            a, b, n = round(x0 * k), round(y0 * k), round(side * k)
            self.phase, self.frame = kind.split("-")[0], (x0 / img.width, y0 / img.height, side / img.width, side / img.height)
            step = lambda lo, hi: (lambda f, t, i=i: progress((i + lo + f * (hi - lo)) / len(regions), t)) if progress else None
            size = closer(n)
            if n < 700:
                big = self.draw(img.crop((x0, y0, x0 + side, y0 + side)), 960 / side, strength, progress=step(0, 0.25), near=1.8)
            else:
                big = out.crop((a, b, a + n, b + n))
            big = self.photo(big.resize((size, size), Image.LANCZOS), kind, progress=step(0.25, 1))
            # only the head itself, round and soft: what is behind it is drawn sharper in the whole picture
            r = (torch.arange(n) + 0.5) / n - 0.5
            m = ((0.40 - torch.hypot(r[:, None], r[None])) / 0.10).clamp(0, 1)
            m = Image.fromarray((m * m * (3 - 2 * m) * 255).byte().numpy())
            out.paste(big.resize((n, n), Image.LANCZOS), (a, b), m)
        return out

    def touch(self, out, src, box, kind="all", progress=None):
        """Three other drawings, then the part as it is, of one part of a finished picture: photographic, richer, and close to the source.
        box: the part, in pixels of the finished picture. Gives [(picture of the part and what is around it, its place)]."""
        x, y, w, h = box
        head = kind != "all"
        if head:
            n = min(960, max(160, round(max(w, h) * 1.5)), *out.size)
        else:
            n = next(s for s in (512, 768, 960) if s >= max(w, h) + 64 or s == 960)
        a = round(min(max(0, x + w / 2 - n / 2), max(0, out.width - n)))
        b = round(min(max(0, y + h / 2 - n / 2), max(0, out.height - n)))
        cw, ch = min(n, out.width - a), min(n, out.height - b)
        old = out.crop((a, b, a + cw, b + ch))
        whole = Image.fromarray(np.pad(np.asarray(old), ((0, n - ch), (0, n - cw), (0, 0)), "edge"))
        k = out.width / src.width
        part = src.resize((max(16, round(cw / k)), max(16, round(ch / k))), Image.LANCZOS, box=(a / k, b / k, min(src.width, (a + cw) / k), min(src.height, (b + ch) / k)))
        # soft edge: full inside the chosen part, gone 32 px outside it
        d = lambda size, lo, hi: np.clip(1 - np.maximum(lo - np.arange(size), np.arange(size) - hi).clip(0) / 32, 0, 1)
        m = Image.fromarray((np.outer(d(ch, y - b, y + h - b), d(cw, x - a, x + w - a)) * 255).astype(np.uint8))
        step = lambda lo, hi: (lambda f, _: progress(lo + (hi - lo) * f)) if progress else None
        if head:  # drawn enlarged, as in refine: a small face loses its smile otherwise
            # more than 0.25 bends the mouth, so the richer one starts from a richer drawing instead
            base = lambda strength, near, lo: self.draw(part, 960 / part.width, strength, progress=step(lo, lo + 0.05), near=near).resize((closer(n),) * 2, Image.LANCZOS)
            calm, big, rich = base(0.8, 1.8, 0), base(1.0, 1.8, 0.05) if n < 700 else old.resize((closer(n),) * 2, Image.LANCZOS), base(1.25, 2.0, 0.1)
            new = [self.photo(big, kind, 0.25, 2, step(0.15, 0.5)), self.photo(rich, kind, 0.25, 3, step(0.5, 0.85)), self.photo(calm, kind, 0.12, 1, step(0.85, 1))]
        else:  # a second photographic pass tears cloth and invents buttons; a stronger first pass only adds texture
            new = [self.photo(whole, kind, 0.25, progress=step(0, 0.85)),
                   self.draw(part, cw / part.width, 1.4, CLOSE, step(0.85, 0.93), 2.4), self.draw(part, cw / part.width, 0.5, CLOSE, step(0.93, 1), 1.4)]
        self.net.to("cpu")
        return [(Image.composite(p.crop((0, 0, cw, ch)) if p.size == (n, n) and not head else p.resize((cw, ch), Image.LANCZOS), old, m), (a, b)) for p in new] + [(old, (a, b))]

    def auto(self, img, scale=4.0, detail=0.32, regions=None, progress=None, design=True):
        """Everything by itself: whole picture first, then every head it finds."""
        img = img.convert("RGB")
        want = min(scale, MAX_SIDE / max(img.size))
        # small pictures are always drawn at 4x: at 2x thin and small things are too small to draw right
        scale = max(want, min(4.0, DRAW_SIDE / max(img.size)))
        regions = find_people(img) if regions is None else regions
        heads = regions
        regions = worth(regions, img, scale) if design else []
        self.regions = regions
        self.log(f"regions: {regions}")
        self.phase, self.tile, self.frame = "whole", None, (0, 0, 1, 1)
        t0 = time.time()
        share = 0.7 if regions else 1.0
        cb = lambda a, b: (lambda f, _: progress(a + b * f, time.time() - t0)) if progress else None
        # 0.32 is the model as its makers trained it; the setting moves its detail part around that
        strength, near = level(detail)
        out = self.draw(img, scale, strength, CLOSE if design else STRIDE, cb(0, share), near)
        out = calm_skin(out, img, heads)
        if regions:
            out = self.refine(out, img, regions, min(1.25, strength), cb(share, 1 - share))
        self.net.to("cpu")
        if scale > want:
            out = out.resize((round(img.width * want), round(img.height * want)), Image.LANCZOS)
        self.log(f"whole job {time.time() - t0:.0f}s")
        return out


MAX_SIDE, DRAW_SIDE = 8000, 6000


def level(detail):
    """From true to the source (0.15) to inventive (0.55): how much the model adds, and how closely light and colour follow the source."""
    at = (0.15, 0.25, 0.32, 0.42, 0.55)
    return float(np.interp(detail, at, (0.3, 0.72, 1.0, 1.25, 1.45))), float(np.interp(detail, at, (1.4, 2.2, 2.2, 2.2, 2.6)))


HOT, COOL = 84, 77  # degrees: most cards slow themselves down a little above 84


def square(img, x, y, w, h):
    side = min(round(max(w, h)), *img.size)
    return side, min(max(0, round(x + w / 2 - side / 2)), img.width - side), min(max(0, round(y + h / 2 - side / 2)), img.height - side)


def closer(n):
    """The size a head of n pixels is drawn at before it is shrunk into the picture: sizes that whole tiles cover without waste."""
    return 512 if n <= 400 else 768 if n <= 640 else 960 if n <= 960 else 1408


def worth(regions, img, k):
    """Heads that gain from a closer look. The biggest are already drawn large enough in the whole picture, and a crowd would
    take too long: then the biggest ones come first."""
    left, out = 18, []
    for r in sorted(regions, key=lambda r: -r[3]):
        n = square(img, *r[1:])[0] * k
        cost = {512: 1, 768: 3, 960: 4, 1408: 9}[closer(n)]
        if n <= 1500 and cost <= left:
            out.append(r); left -= cost
    return out


_SKIN = "photo of a person, %s, natural skin texture with pores, individual hair strands, film photograph, professional photograph, sharp focus"
WORDS = {
    "all": "professional photograph, natural material texture, fine realistic detail, sharp focus",
    "head": _SKIN % "face",
    "head-side": _SKIN % "side view",
    "avoid": "painting, illustration, cartoon, 3d render, airbrushed skin, plastic, distorted face, soft focus, blurry, lowres, oversharpened, jpeg artifacts, noise, deformed, text, watermark",
}


def find_people(img):
    """Heads from body keypoints, so side and back views count too."""
    w = os.path.join(M, "person", "yolo11s-pose.pt")
    if not os.path.exists(w):
        return []
    from ultralytics import YOLO
    net, found, out = YOLO(w), [], []
    for size in (1280, 640):  # large finds small people, small finds the ones that fill the picture
        k = net.predict(img, imgsz=size, conf=0.35, verbose=False, device="cpu")[0]
        found += zip(k.boxes.xywh.tolist(), k.keypoints.data.tolist())
    for box, pts in sorted(found, key=lambda f: -sum(p[2] for p in f[1][:5])):  # the clearest view of a head comes first
        ok = [p for p in pts[:5] if p[2] > 0.4]
        if not ok:
            continue
        sh = abs(pts[5][0] - pts[6][0]) if min(pts[5][2], pts[6][2]) > 0.4 else 0
        spread = max(max(p[0] for p in ok) - min(p[0] for p in ok), max(p[1] for p in ok) - min(p[1] for p in ok))
        size = max(sh * 1.3, spread * 3, 0.22 * max(box[2], box[3]))
        size *= 1.35
        ears = [p for p in pts[3:5] if p[2] > 0.4] or ok  # ears sit in the middle of a head, the nose does not
        cx, cy = (sum(p[i] for p in ears) / len(ears) for i in (0, 1))
        cy -= size * 0.05
        if size >= 24:
            side_view = (pts[3][2] > 0.4) != (pts[4][2] > 0.4)  # only one ear can be seen
            x, y, side = cx, cy, size
            if pts[0][2] > 0.4:  # the face can be seen: closer, and between ears and nose, so that teeth and eyes are not near the edge
                x, y = ((pts[0][0] + ears[0][0]) / 2, (pts[0][1] + ears[0][1]) / 2) if side_view else pts[0][:2]
                x, y, side = (cx + x) / 2, (cy + y) / 2, size * 0.8
            if any(math.hypot(x - a - c / 2, y - b - c / 2) < 0.4 * max(side, c) for _, a, b, c, _ in out):
                continue  # the same head, found at both sizes
            out.append(("head-side" if side_view else "head", x - side / 2, y - side / 2, side, side))
    return out


def find_hands(img):
    """Where the middle of each hand is: a little past the wrist, on the line from the elbow."""
    w = os.path.join(M, "person", "yolo11s-pose.pt")
    if not os.path.exists(w):
        return []
    from ultralytics import YOLO
    net, out = YOLO(w), []
    for size in (1280, 640):
        for p in net.predict(img, imgsz=size, conf=0.35, verbose=False, device="cpu")[0].keypoints.data.tolist():
            for e, h in ((7, 9), (8, 10)):
                if len(p) > h and p[h][2] > 0.4:
                    k = 0.35 if p[e][2] > 0.4 else 0
                    out.append((p[h][0] + k * (p[h][0] - p[e][0]), p[h][1] + k * (p[h][1] - p[e][1])))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("input"); ap.add_argument("output")
    ap.add_argument("--scale", type=float, default=4); ap.add_argument("--detail", type=float, default=0.32)
    ap.add_argument("--fast", action="store_true")
    a = ap.parse_args()
    last = [0]
    def show(f, t):
        if f - last[0] >= 0.05:
            last[0] = f; print(f"{f:.0%} {t:.0f}s", flush=True)
    Engine(log=lambda m: print(m, flush=True)).auto(Image.open(a.input), a.scale, a.detail, None, show, not a.fast).save(a.output)
