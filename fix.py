"""Repairs a marked part of a picture: the part is painted over and drawn again by FLUX.2 klein 4B (Apache 2.0), which runs as
a program of its own (stable-diffusion.cpp). It is 7 GB, so it is fetched the first time somebody asks for it."""
import hashlib, json, os, random, re, shutil, subprocess, threading, time, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image, ImageChops, ImageFilter

HF, SD = "https://huggingface.co/", "https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1352-400a530/"
FILES = [  # where it goes, where it comes from, bytes, sha256
    ("models/klein-Q6_K.gguf", HF + "unsloth/FLUX.2-klein-4B-GGUF/resolve/main/flux-2-klein-4b-Q6_K.gguf", 3409125952, "ef08c2867754b9c628d4440871739895a7dc7d57a66d4ed5b708246aca657c7f"),
    ("models/Qwen3-4B-Q4_K_M.gguf", HF + "unsloth/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf", 2497281312, "f6f851777709861056efcdad3af01da38b31223a3ba26e61a4f8bf3a2195813a"),
    ("models/vae.safetensors", HF + "black-forest-labs/FLUX.2-klein-4B/resolve/main/vae/diffusion_pytorch_model.safetensors", 168120878, "ca70d2202afe6415bdbcb8793ba8cd99fd159cfe6192381504d6c4d3036e0f04"),
    ("sd.zip", SD + "sd-master-400a530-bin-win-cuda12-x64.zip", 469140199, "5418d1f04722f90dcbe6355371769899b677ada42e02af088ad62c6f86093b54"),
    ("cudart.zip", SD + "cudart-sd-bin-win-cu12-x64.zip", 563452046, "fe20366827d357c00797eebb58244dddab7fd9a348d70090c3871004c320f38d"),
]
TOTAL, PIECE = sum(f[2] for f in FILES), 16 << 20
HIDDEN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
TAIL = (" Photorealistic, correct human anatomy, no green left. Any skin is smooth, soft and even, of the same age and tone as the skin next to it: "
        "no wrinkles, no creases, no veins, no body hair. Keep everything else exactly the same.")
HAND = "the hand of this person, joined to the wrist, one thumb and four fingers in a natural pose"
PLAIN = "Replace the green area with what naturally belongs there, so the photo looks complete and real."


class Pack:
    """The files of the repair, fetched in pieces: a stopped or broken download goes on where it was."""

    def __init__(self, root, folders=()):
        self.root, self.folders = root, folders
        self.state, self.got, self.error, self.speed = "missing", 0, None, None
        self.stop, self.lock = threading.Event(), threading.Lock()
        if os.path.exists(self.path("ready")) and all(os.path.exists(self.path(f[0])) and os.path.getsize(self.path(f[0])) == f[2] for f in FILES[:3]) and os.path.exists(self.path("sd/sd-cli.exe")):
            self.state = "ready"

    path = lambda self, p: os.path.join(self.root, *p.split("/"))

    def info(self):
        return {"state": self.state, "progress": self.got / TOTAL, "error": self.error, "gb": round(TOTAL / 1e9, 1),
                "left": (TOTAL - self.got) / self.speed if self.speed and self.state == "work" else None}

    def start(self):
        with self.lock:
            if self.state in ("work", "ready"):
                return
            self.state, self.error, self.got, self.speed = "work", None, 0, None
            self.stop.clear()
        os.makedirs(self.root, exist_ok=True)
        open(self.path("wanted"), "w").close()  # until it is all here: the next start of the program goes on
        threading.Thread(target=self.run, daemon=True).start()

    def resume(self):
        if self.state != "ready" and os.path.exists(self.path("wanted")):
            self.start()

    def cancel(self):
        self.stop.set()
        if os.path.exists(self.path("wanted")):
            os.remove(self.path("wanted"))

    def run(self):
        try:
            os.makedirs(self.path("models"), exist_ok=True)
            have = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(self.root) for f in fs)
            if shutil.disk_usage(self.root).free < TOTAL * 1.2 + (1 << 30) - have:
                raise OSError("No space left")
            threading.Thread(target=self.watch, daemon=True).start()
            for to, url, size, sha in FILES:
                self.fetch(self.path(to), url, size, sha)
            for z in ("cudart.zip", "sd.zip"):
                with zipfile.ZipFile(self.path(z)) as f:
                    f.extractall(self.path("sd"))
            open(self.path("ready"), "w").close()
            for z in ("cudart.zip", "sd.zip"):
                os.remove(self.path(z))
            os.remove(self.path("wanted"))
            self.state = "ready"
        except InterruptedError:
            self.state = "missing"
        except Exception as e:
            print("pack:", type(e).__name__, e, flush=True)
            self.state, self.error = "error", ("الهارد مليان. محتاجين حوالي 10 جيجا فاضيين." if "No space" in str(e) else "التحميل وقف. اتأكد إن النت شغال وجرّب، وهيكمّل من مكانه.")

    def watch(self):
        seen = []
        while self.state == "work":
            seen = (seen + [(time.time(), self.got)])[-20:]
            if len(seen) > 5 and seen[-1][1] > seen[0][1]:
                self.speed = (seen[-1][1] - seen[0][1]) / (seen[-1][0] - seen[0][0])
            time.sleep(1.5)

    def sum(self, p):
        h = hashlib.sha256()
        with open(p, "rb") as f:
            while b := f.read(8 << 20):
                h.update(b)
                self.check()
        return h.hexdigest()

    def check(self):
        if self.stop.is_set():
            raise InterruptedError

    def fetch(self, to, url, size, sha):
        base = self.got
        if os.path.exists(to) and os.path.getsize(to) == size and self.sum(to) == sha:
            self.got = base + size
            return
        for d in self.folders:  # the office has them already
            p = os.path.join(d, os.path.basename(to))
            if os.path.exists(p) and os.path.getsize(p) == size:
                try:
                    self.copy(p, to + ".copy", base)
                    if self.sum(to + ".copy") == sha:
                        os.replace(to + ".copy", to)
                        self.got = base + size
                        return
                except OSError as e:
                    print("pack:", e, flush=True)
                self.got = base
        part, note = to + ".part", to + ".pieces"
        try:
            with open(note) as f:
                done = set(json.load(f))
            if os.path.getsize(part) != size:
                raise ValueError
        except (OSError, ValueError):
            done = set()
            with open(part, "wb") as f:
                f.truncate(size)
        n = -(-size // PIECE)
        long = lambda i: min(PIECE, size - i * PIECE)
        self.got = base + sum(long(i) for i in done)
        with open(part, "r+b") as f, ThreadPoolExecutor(8) as ex:
            def piece(i):
                for t in range(6):
                    self.check()
                    try:
                        a = i * PIECE
                        with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": f"bytes={a}-{a + long(i) - 1}"}), timeout=60) as r:
                            if r.status != 206 and n > 1:
                                raise OSError("the server gives no pieces")
                            data = bytearray()
                            while b := r.read(1 << 18):
                                data += b
                                self.check()
                        if len(data) != long(i):
                            raise OSError("cut short")
                        break
                    except InterruptedError:
                        raise
                    except Exception:
                        if t == 5:
                            raise
                        time.sleep(2 + 3 * t)
                with self.lock:  # on the disk first, then in the notes: a crash must not leave holes
                    f.seek(a); f.write(data); f.flush(); os.fsync(f.fileno())
                    done.add(i)
                    with open(note + ".new", "w") as g:
                        json.dump(sorted(done), g)
                    os.replace(note + ".new", note)
                    self.got += len(data)
            jobs = [ex.submit(piece, i) for i in range(n) if i not in done]
            try:
                for j in jobs:
                    j.result()
            except BaseException:
                for j in jobs:
                    j.cancel()
                raise
        good = self.sum(part) == sha
        os.remove(note)
        if not good:
            os.remove(part)
            raise ValueError(f"{os.path.basename(to)} arrived damaged")
        os.replace(part, to)

    def copy(self, a, b, base):
        with open(a, "rb") as f, open(b, "wb") as g:
            while d := f.read(8 << 20):
                self.check()
                g.write(d)
                self.got = base + f.tell()


def frame(mask, size):
    """The square around the marks with enough of the picture to understand it, and the size it is drawn at."""
    W, H = size
    x0, y0, x1, y1 = mask.getbbox()
    kx, ky = W / mask.width, H / mask.height
    x0, y0, x1, y1 = x0 * kx, y0 * ky, x1 * kx, y1 * ky
    side = max(max(x1 - x0, y1 - y0) * 1.9, min(W, H) * 0.16)
    w, h = round(min(side, W)), round(min(side, H))
    a = round(min(max(0, (x0 + x1 - w) / 2), W - w))
    b = round(min(max(0, (y0 + y1 - h) / 2), H - h))
    k = 768 / (w * h) ** 0.5
    return (a, b, w, h), (max(256, round(w * k / 16) * 16), max(256, round(h * k / 16) * 16))


def like(new, was, m):
    """The colours of the drawing as they were around it: outside the marks both pictures show the same things, so every kind of
    colour there (skin, cloth, wall) tells how far the drawing has moved it, and the same colour inside is moved back."""
    H, W = m.shape
    f = 96 / max(H, W)
    size = (max(8, round(W * f)), max(8, round(H * f)))
    little = lambda a: np.stack([np.asarray(Image.fromarray(a[..., c]).resize(size, Image.BOX)) for c in range(3)], -1)
    n, o = little(new), little(was)
    r = np.asarray(Image.fromarray(m).resize(size, Image.BOX))
    out = (r < 0.02) & (np.abs(n - o).max(-1) < 60)  # where they show the same thing
    if out.sum() < 50:
        return new
    y, x = np.mgrid[0:size[1], 0:size[0]].astype(np.float32)
    A, B = n[out], (o - n)[out]
    pa, col = np.stack([y[out], x[out]], -1), n.reshape(-1, 3)
    pos, fix = np.stack([y.ravel(), x.ravel()], -1), np.zeros((n.shape[0] * n.shape[1], 3), np.float32)
    # hue counts more than brightness: a shaded finger is still skin
    key = lambda c: np.concatenate([c.mean(-1, keepdims=True) * 0.35, (c - c.mean(-1, keepdims=True)) * 1.6], -1)
    ka, kc = key(A), key(col)
    for i in range(0, len(col), 512):
        d = ((kc[i:i + 512, None] - ka[None]) ** 2).sum(-1) / (2 * 11 ** 2) + ((pos[i:i + 512, None] - pa[None]) ** 2).sum(-1) / (2 * 16 ** 2)
        w = np.exp(-d) + 1e-9
        fix[i:i + 512] = w @ B / w.sum(-1, keepdims=True)
    fix = fix.reshape(n.shape).clip(-45, 45)
    calm = (max(4, size[0] // 6), max(4, size[1] // 6))  # changes slowly: a pale fingertip must not take the colour of the sky behind it
    big = np.stack([np.asarray(Image.fromarray(fix[..., c]).resize(calm, Image.BOX).resize((W, H), Image.BICUBIC)) for c in range(3)], -1)
    return new + big


def reach(new, was, m):
    """The marks, and what grew out of them: a thumb drawn on past the edge must not be cut there."""
    soft = lambda im: np.asarray(im.filter(ImageFilter.GaussianBlur(2.5))).astype(np.float32)
    moved = Image.fromarray(((np.abs(soft(new) - soft(was)).max(-1) > 26) * 255).astype(np.uint8))
    moved = moved.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(7))
    area = m
    for _ in range(round(max(m.size) * 0.1 / 2)):  # a tenth of the drawing at most
        area = ImageChops.lighter(area, ImageChops.darker(area.filter(ImageFilter.MaxFilter(5)), moved))
    return area


def repair(root, work, eng, out, mask, words="", progress=None, alive=None, count=3):
    """mask: white where the picture is wrong, any size, same shape as the picture.
    Gives [(picture of the part and what is around it, its place)], and last the part as it is."""
    (a, b, w, h), small = frame(mask, out.size)
    old = out.crop((a, b, a + w, b + h))
    part = old.resize(small, Image.LANCZOS)
    k = mask.width / out.width, mask.height / out.height
    m = mask.resize(small, Image.BILINEAR, box=(a * k[0], b * k[1], (a + w) * k[0], (b + h) * k[1])).point(lambda v: 255 * (v > 100))
    given, made = os.path.join(work, "fix_in.png"), os.path.join(work, "fix_%d.png")
    Image.composite(Image.new("RGB", small, (0, 255, 0)), part, m).save(given)
    for i in range(count + 1):
        if os.path.exists(made % i):
            os.remove(made % i)
    eng.rest_all()
    p = lambda f: os.path.join(root, *f.split("/"))
    words = " ".join(words.split())[:300]
    ask = f"Replace the green area with this: {words}. It fits the rest of the photo naturally." if words else PLAIN
    cmd = [p("sd/sd-cli.exe"), "--diffusion-model", p("models/klein-Q6_K.gguf"), "--llm", p("models/Qwen3-4B-Q4_K_M.gguf"), "--vae", p("models/vae.safetensors"),
           "-r", given, "-o", made, "--output-begin-idx", "0", "-b", str(count), "-s", str(random.randrange(1, 1 << 30)), "-p", ask + TAIL,
           "-W", str(small[0]), "-H", str(small[1]), "--cfg-scale", "1.0", "--sampling-method", "euler", "--steps", "4", "--offload-to-cpu",
           "--max-vram", "-0.8"]  # leaves that many GB to the other open programs: without it the card starts swapping and takes ten times as long
    run = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=HIDDEN, cwd=p("sd"))
    said, steps = [b""], [0]

    def listen():
        last = 0
        while c := run.stdout.read1(4096):
            said[0] = (said[0] + c)[-6000:]
            for s in re.findall(rb"\| (\d)/4 ", c):
                if int(s) != last:
                    last = int(s); steps[0] += 1
    ear = threading.Thread(target=listen, daemon=True)
    ear.start()
    try:
        t0 = time.time()
        while run.poll() is None:
            time.sleep(0.4)
            if alive:
                alive()
            if progress:
                n = steps[0]
                progress(min(0.84, max(0.02 + 0.06 * min(1, (time.time() - t0) / 25), 0.08 + 0.76 * n / (4 * count))))
    finally:
        if run.poll() is None:
            run.kill()
            run.wait()
    ear.join(3)
    if run.returncode or not all(os.path.exists(made % i) for i in range(count)):
        t = said[0].decode("utf-8", "replace")
        print(t[-3000:], flush=True)
        raise RuntimeError("out of memory" if re.search("out of memory|failed to allocate|alloc.*fail", t, re.I) else f"repair stopped ({run.returncode})")

    # what is marked goes into the picture, and what was drawn on past its edge, with a narrow soft edge
    was, inside = np.asarray(part).astype(np.float32), np.asarray(m, np.float32) / 255
    news, areas = [], []
    for i in range(count):
        with Image.open(made % i) as im:
            new = like(np.asarray(im.convert("RGB")).astype(np.float32), was, inside)
        news.append(Image.fromarray(new.clip(0, 255).round().astype(np.uint8)))
        areas.append(reach(news[-1], part, m))
    grow = max(3, round(small[0] * 0.015) // 2 * 2 + 1)
    x0, y0, x1, y1 = zip(*(r.filter(ImageFilter.MaxFilter(grow)).getbbox() for r in areas))
    pad = 24
    x0, y0, x1, y1 = max(0, min(x0) - pad), max(0, min(y0) - pad), min(small[0], max(x1) + pad), min(small[1], max(y1) + pad)
    fx, fy = w / small[0], h / small[1]
    place = [round(x0 * fx), round(y0 * fy), round(x1 * fx), round(y1 * fy)]
    pw, ph = place[2] - place[0], place[3] - place[1]
    under = old.crop(place)
    res = []
    for i, (new, r) in enumerate(zip(news, areas)):
        edge = r.filter(ImageFilter.MaxFilter(grow)).filter(ImageFilter.GaussianBlur(small[0] * 0.007)).crop((x0, y0, x1, y1)).resize((pw, ph), Image.BICUBIC)
        new = new.crop((x0, y0, x1, y1))
        if fx > 1.35:  # the finished picture is sharper than the drawing: enlarge it like the rest of the picture
            s = min(fx, 1600 / max(new.size))
            step = (lambda f, _, i=i: progress(0.85 + 0.15 * (i + f) / count)) if progress else None
            if s > 1.05:
                new = eng.draw(new, s, 1.0, progress=step)
        res.append((Image.composite(new.resize((pw, ph), Image.LANCZOS), under, edge), (a + place[0], b + place[1])))
    eng.net.to("cpu")
    return res + [(under, (a + place[0], b + place[1]))]
