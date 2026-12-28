"""Diqqa: the window for engine.py. A small server on 127.0.0.1 and an app window; nothing leaves this PC."""
import types, ctypes, gc, hashlib, io, json, math, os, queue, re, shutil, socket, subprocess, sys, threading, time, urllib.request, uuid

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
INSTALLED = os.path.exists(os.path.join(ROOT, "installed.txt"))  # put there by Setup
HOME = os.path.join(os.environ["LOCALAPPDATA"], "Diqqa") if INSTALLED else ROOT  # everything the program writes for itself
HOME = os.environ.get("DIQQA_HOME", HOME)
os.makedirs(HOME, exist_ok=True)
if sys.stdout is None:  # started without a console
    sys.stdout = sys.stderr = open(os.path.join(HOME, "log.txt"), "w", encoding="utf-8", buffering=1)
os.environ.update(YOLO_OFFLINE="true", YOLO_AUTOINSTALL="false", YOLO_CONFIG_DIR=HOME, MPLCONFIGDIR=HOME, HF_HUB_OFFLINE="1")

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
import fix

VERSION, PORT = "1.3", int(os.environ.get("DIQQA_PORT", 7867))
DATA = os.environ.get("DIQQA_DATA", os.path.join(HOME, "library"))  # source copies, thumbnails, the list itself
NEWS = "بقى فيه زرار «صلّح غلطة»: لوّن على إيد أو حاجة شكلها غلط، والبرنامج يرسمها من جديد."
LIST, MAX_SIDE, MIN_SIDE, DRAW_SIDE = os.path.join(DATA, "library.json"), 8000, 64, 6000
HIDDEN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0



def pictures():
    if not INSTALLED:
        return os.path.join(ROOT, "outputs")
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
        return os.path.join(os.path.expandvars(winreg.QueryValueEx(k, "My Pictures")[0]), "Diqqa")


Image.MAX_IMAGE_PIXELS = 200_000_000
os.makedirs(DATA, exist_ok=True)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/ui", StaticFiles(directory=os.path.join(ROOT, "ui")))


# ---------------------------------------------------------------- the list of pictures, kept between sessions
class Library:
    LIVE = ("progress", "phase", "tile", "began", "left", "touch", "rest")  # only meaningful while a picture is being drawn

    def __init__(self):
        self.lock = threading.RLock()
        self.items, self.out = {}, pictures()
        self.pace = {"design": [2.4, 20], "fast": [2.0, 20]}  # seconds per tile, and per tile of a head, corrected after every job
        try:
            with open(LIST, encoding="utf-8") as f:
                d = json.load(f)
            self.items = {i["id"]: i for i in d["items"]}
            self.out, self.pace = d.get("out", self.out), {**self.pace, **{k: v for k, v in d.get("speed3", {}).items() if isinstance(v, list) and len(v) == 2}}
        except FileNotFoundError:
            pass
        except Exception as e:  # a damaged list must not stop the program; keep it aside
            print("library unreadable:", e, flush=True)
            shutil.copy(LIST, LIST + ".bad")
        for i in self.items.values():
            if i["state"] in ("wait", "work"):  # closed in the middle
                i["state"] = "draft"

    def save(self):
        with self.lock:
            keep = [{k: v for k, v in i.items() if k not in self.LIVE} for i in self.items.values()]
            tmp = LIST + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"items": keep, "out": self.out, "speed3": self.pace}, f, ensure_ascii=False, indent=1)
            os.replace(tmp, LIST)

    def get(self, id):
        with self.lock:
            if id not in self.items:
                raise HTTPException(404, "الصورة دي مش في القايمة.")
            return self.items[id]

    def update(self, it, **kw):
        with self.lock:
            it.update(kw)
            self.save()


lib = Library()
file_of = lambda it, name: os.path.join(DATA, it["id"], name)


LOADING = 20  # seconds before the first tile


def tiles(w, h, scale):
    """How many tiles the engine draws: small pictures are drawn at 4x and then reduced."""
    k = drawn_at(w, h, scale)
    return steps(w * k) * steps(h * k)


def drawn_at(w, h, scale):
    return max(min(scale, MAX_SIDE / max(w, h)), min(4.0, DRAW_SIDE / max(w, h)))


def steps(px):
    return max(1, math.ceil((px - 512) / 448) + 1)


def part_tiles(w, h, scale, regions):
    """The same for heads, counted in tiles of the photo model. Small ones are first drawn from the source, a little more work."""
    import engine
    k = drawn_at(w, h, scale)
    im = types.SimpleNamespace(width=w, height=h, size=(w, h))
    sizes = [engine.square(im, *r[1:])[0] * k for r in engine.worth(regions, im, k)]
    return sum({512: 1, 768: 3, 960: 4, 1408: 9}[engine.closer(n)] + (0.4 if n < 700 else 0) for n in sizes)


# ---------------------------------------------------------------- one worker, one picture at a time
class Stopped(Exception):
    pass


class Worker(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.queue, self.stop, self.engine, self.current = queue.Queue(), threading.Event(), None, None

    def load(self):
        if self.engine is None:
            import engine
            self.engine = engine.Engine(log=lambda m: print(m, flush=True))
        return self.engine

    def run(self):
        awake = lambda on: os.name == "nt" and ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)
        while True:
            awake(not self.queue.empty())  # the PC may not fall asleep in the middle of a picture
            job = self.queue.get()
            if isinstance(job, tuple):
                self.touch(lib.items.get(job[0]), job[1])
                continue
            it = lib.items.get(job)
            with lib.lock:
                if not it or it["state"] != "wait":
                    continue  # taken out of the queue meanwhile
                self.stop.clear()
                self.current = it["id"]
                awake(True)
                it.update(state="work", progress=0, phase="prepare", tile=None, began=time.time(), left=None)
            try:
                self.draw(it)
            except Stopped:
                lib.update(it, state="draft")
            except Exception as e:
                import traceback
                traceback.print_exc()
                lib.update(it, state="error", error=explain(e))
            finally:
                self.current = None
                self.free()

    def draw(self, it):
        o = it["options"]
        if not os.path.exists(file_of(it, "source.png")):
            raise ValueError("نسخة الصورة الأصلية اتمسحت. ضيفها من جديد.")
        eng = self.load()

        design, n = o["mode"] == "design", tiles(it["w"], it["h"], o["scale"])
        per_tile, per_part = lib.pace[o["mode"]]
        marks = {}

        def progress(f, _):
            """The engine counts tiles; people see time."""
            if self.stop.is_set():
                raise Stopped
            now, parts = time.time(), part_tiles(it["w"], it["h"], o["scale"], eng.regions)
            share = 0.7 if eng.regions else 1.0
            marks.setdefault("first", now)
            if f > share:
                marks.setdefault("parts", now)
            whole, part = min(1, f / share), max(0, (f - share) / (1 - share)) if share < 1 else 0
            done, total = LOADING + n * per_tile * whole + parts * per_part * part, LOADING + n * per_tile + parts * per_part
            speed = min(2.5, max(0.4, (now - it["began"]) / done)) if done > 0.15 * total else 1
            it.update(progress=done / total, left=(total - done) * speed, phase=eng.phase, tile=eng.tile, rest=eng.resting)

        if self.stop.is_set():
            raise Stopped
        with Image.open(file_of(it, "source.png")) as im:
            img = im.convert("RGB")
        res = eng.auto(img, o["scale"], o["detail"], progress=progress, design=design)
        if self.stop.is_set():
            raise Stopped
        it.update(phase="save", tile=None, rest=False, progress=1, left=0, drawn=time.time())
        os.makedirs(lib.out, exist_ok=True)
        path = os.path.join(lib.out, f"{it['name']}_{res.width}x{res.height}_{time.strftime('%Y%m%d-%H%M%S')}.{o['format']}")
        res.save(path, **({"quality": 96, "subsampling": 0} if o["format"] == "jpg" else {"compress_level": 3}))
        took = time.time() - it["began"]
        with lib.lock:
            mix = lambda old, new: 0.5 * old + 0.5 * new
            if n >= 30:
                lib.pace[o["mode"]][0] = mix(per_tile, (marks.get("parts", it["drawn"]) - marks["first"]) / n)
            parts = part_tiles(it["w"], it["h"], o["scale"], eng.regions)
            if parts >= 1 and "parts" in marks:
                lib.pace[o["mode"]][1] = mix(per_part, (it["drawn"] - marks["parts"]) / parts)
            lib.update(it, state="done", path=path, rw=res.width, rh=res.height, bytes=os.path.getsize(path), took=took,
                       finished=time.time(), regions=[[k.split("-")[0], *(float(v) for v in (x / it["w"], y / it["h"], w / it["w"], h / it["h"]))]
                                for k, x, y, w, h in eng.regions])

    def touch(self, it, t):
        """Draws three other versions of one part of a finished picture."""
        with lib.lock:
            if not it or it.get("touch") is not t or t["state"] != "wait":
                return
            self.stop.clear()
            self.current = it["id"]
            t.update(state="work", began=time.time())

        def progress(f):
            if self.stop.is_set():
                raise Stopped
            gone = time.time() - t["began"]
            t.update(progress=f, left=gone * (1 - f) / f if f > 0.1 else None)
        try:
            eng = self.load()
            out = result_of(it)
            with Image.open(file_of(it, "source.png")) as im:
                src = im.convert("RGB")
            x, y, w, h = (round(v * s) for v, s in zip(t["box"], (out.width, out.height) * 2))
            cx, cy = t["box"][0] + t["box"][2] / 2, t["box"][1] + t["box"][3] / 2
            head = any(r[1] < cx < r[1] + r[3] and r[2] < cy < r[2] + r[4] for r in it.get("regions") or [])
            if t.get("fix"):
                def alive():
                    if self.stop.is_set():
                        raise Stopped
                with Image.open(file_of(it, "mask.png")) as im:
                    marks, words = im.convert("L"), t["words"]
                if not words.strip():  # a hand that is marked whole cannot be seen by the one who draws: without a word it would be left out
                    from engine import find_hands
                    k = marks.width / src.width, marks.height / src.height
                    at = lambda p: (min(marks.width - 1, max(0, int(p[0] * k[0]))), min(marks.height - 1, max(0, int(p[1] * k[1]))))
                    if any(marks.getpixel(at(p)) > 100 for p in find_hands(src)):
                        words = fix.HAND
                new = fix.repair(pack.root, os.path.join(DATA, it["id"]), eng, out, marks, words, progress, alive)
            else:
                new = eng.touch(out, src, (x, y, w, h), "head" if head else "all", progress)
            for n, (p, _) in enumerate(new):
                p.save(file_of(it, f"touch{n}.png"), compress_level=1)
            (p, (a, b)) = new[0]
            t.update(at=[a, b], place=[a / out.width, b / out.height, p.width / out.width, p.height / out.height], state="ready", progress=1)
        except Stopped:
            it["touch"] = None
        except Exception as e:
            import traceback
            traceback.print_exc()
            t.update(state="error", error=e.detail if isinstance(e, HTTPException) else explain(e))
        finally:
            self.current = None
            self.free()

    def free(self):
        try:
            import torch
            gc.collect(); torch.cuda.empty_cache()
        except Exception:
            pass


def result_of(it):
    """The finished picture as it is on the disk now."""
    p = it.get("path")
    if not p or not os.path.exists(p):
        raise HTTPException(404, "الصورة مش في مكانها. ممكن تكون اتنقلت أو اتمسحت.")
    with Image.open(p) as im:
        if im.size != (it["rw"], it["rh"]):
            raise HTTPException(409, "الصورة اتغيّر مقاسها بره البرنامج، فمش هينفع نعدّل عليها.")
        return im.convert("RGB")


def write(img, path):
    """Beside the old file first: a full disk must not cost the picture."""
    tmp = path + ".part"
    try:
        jpg = path.lower().endswith(".jpg")
        img.save(tmp, "JPEG" if jpg else "PNG", **({"quality": 96, "subsampling": 0} if jpg else {"compress_level": 3}))
        os.replace(tmp, path)
    except PermissionError:
        raise HTTPException(409, "الصورة مفتوحة في برنامج تاني. اقفلها وجرّب.")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def explain(e):
    if isinstance(e, ValueError) and "الصورة" in str(e):
        return str(e)
    t = f"{type(e).__name__}: {e}"
    if "OutOfMemory" in t or "out of memory" in t:
        return "ذاكرة كارت الشاشة اتملت. اقفل البرامج التقيلة زي الفوتوشوب والبريمير وجرّب تاني."
    if "NVIDIA" in t or "CUDA" in t and "available" in t:
        return "البرنامج محتاج كارت شاشة NVIDIA وتعريف محدّث."
    if isinstance(e, PermissionError) or isinstance(e, FileNotFoundError):
        return "مش قادر أحفظ في الفولدر ده. اختار فولدر تاني وجرّب."
    if "No space" in t:
        return "الهارد مليان. فضّي مساحة وجرّب تاني."
    return "حصلت مشكلة وإحنا بنرسم الصورة: " + t[:200]


worker = Worker()
to_scan = queue.Queue()


def scout():
    """Counts heads in every added picture, so the time shown before starting is honest."""
    while True:
        it = lib.items.get(to_scan.get())
        try:
            if it:
                import engine
                with Image.open(file_of(it, "source.png")) as im:
                    found = engine.find_people(im.convert("RGB"))
                lib.update(it, people={s: part_tiles(it["w"], it["h"], s, found) for s in (2, 4)})
        except Exception as e:  # only the estimate suffers
            print("scout:", e, flush=True)


def settings():
    try:
        with open(os.path.join(ROOT, "updates.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


pack = fix.Pack(os.environ.get("DIQQA_FIX", os.path.join(ROOT, "fix")), settings().get("pack", []))


# ---------------------------------------------------------------- new versions, from the office folder or the internet
class Updater(threading.Thread):
    """Looks for a newer version, copies it here, and has it installed on request or when the program closes.
    updates.json: the folders and web addresses to look in, and the key every update must be signed with: who can write to the
    shared folder, or stand between here and the web, still cannot make other PCs run something else."""

    def __init__(self):
        super().__init__(daemon=True)
        self.found, self.file, self.sha = None, None, None
        self.dir = os.path.join(HOME, "update")
        try:
            c = settings()
            self.folders, self.key = [os.environ["DIQQA_UPDATES"]] if "DIQQA_UPDATES" in os.environ else c["folders"] + c.get("web", []), int(c["key"], 16)
        except Exception:
            self.folders = []

    def run(self):
        time.sleep(5)
        while self.folders and INSTALLED:
            self.clean()
            for d in self.folders:
                try:
                    if self.look(d):
                        break
                except FileNotFoundError:
                    pass
                except Exception as e:  # no network today: the next look may work
                    print("update:", e, flush=True)
            time.sleep(600)

    def signed(self, text, sig):
        n = (self.key.bit_length() + 7) // 8
        want = b"\x00\x01" + b"\xff" * (n - 54) + b"\x00" + bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(text.encode()).digest()
        return pow(int(sig, 16), 65537, self.key).to_bytes(n, "big") == want

    def look(self, folder):
        """True if this folder has answered, whether or not it holds something new."""
        web = folder.startswith(("https://", "http://127.0.0.1:"))
        if web:
            with urllib.request.urlopen(folder + "latest.json", timeout=20) as r:
                j = json.loads(r.read(1 << 20))
        else:
            with open(os.path.join(folder, "latest.json"), encoding="utf-8") as f:
                j = json.load(f)
        if not self.signed(j["data"], j["sig"]):
            raise ValueError("signature is wrong, ignored")
        d = json.loads(j["data"])
        number = lambda v: [int(x) for x in v.split(".")]
        mine = d["files"].get(VERSION)
        if number(d["version"]) <= number(VERSION) or not mine or self.found and self.found["version"] == d["version"]:
            return True
        os.makedirs(self.dir, exist_ok=True)
        to = os.path.join(self.dir, f"Diqqa-Update-{number(d['version'])[0]}.{number(d['version'])[1]}.exe")
        if not os.path.exists(to) or self.sum(to) != mine["sha"]:
            if shutil.disk_usage(self.dir).free < 2 * mine["size"] + (500 << 20):
                raise OSError("disk is full")
            if web:
                self.download(folder + os.path.basename(mine["file"]), to + ".part", mine["size"])
            else:
                shutil.copyfile(os.path.join(folder, os.path.basename(mine["file"])), to + ".part")
            if self.sum(to + ".part") != mine["sha"]:
                os.remove(to + ".part")
                raise ValueError("copied wrong")
            os.replace(to + ".part", to)
        self.file, self.sha = to, mine["sha"]
        self.found = {"version": d["version"], "news": d.get("news", "")}
        return True

    @staticmethod
    def download(url, to, size):
        """Goes on where the last try stopped."""
        have = os.path.getsize(to) if os.path.exists(to) else 0
        if have >= size:
            return
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {}), timeout=60) as r:
            with open(to, "ab" if r.status == 206 else "wb") as f:
                while b := r.read(1 << 20):
                    f.write(b)
        if os.path.getsize(to) != size:
            raise OSError("cut short, goes on later")

    @staticmethod
    def sum(p):
        with open(p, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    def install(self, reopen):
        """Starts the update; it waits until this program has closed."""
        if not self.found or self.sum(self.file) != self.sha:
            return False
        subprocess.Popen([self.file, "/auto", ROOT] + (["/open"] if reopen else []), cwd=self.dir)
        self.found = None
        return True

    def clean(self):
        """The files of updates that are already in."""
        for f in os.listdir(self.dir) if os.path.isdir(self.dir) else []:
            m = re.search(r"(\d+)\.(\d+)\.exe", f)
            if not m or [int(m[1]), int(m[2])] <= [int(x) for x in VERSION.split(".")]:
                try:
                    os.remove(os.path.join(self.dir, f))
                except OSError:  # it is still closing
                    pass


updater = Updater()


# ---------------------------------------------------------------- http
@app.middleware("http")
async def only_this_window(req: Request, call_next):
    # other websites open in a browser must not be able to drive the program or show its pictures
    if req.headers.get("host") != f"127.0.0.1:{PORT}" or (req.method == "POST" and req.headers.get("x-app") != "1"):
        return PlainTextResponse("no", 403)
    r = await call_next(req)
    r.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if req.url.path == "/" or req.url.path.startswith("/ui"):
        r.headers["Cache-Control"] = "no-cache"
    return r


@app.get("/")
def home():
    return FileResponse(os.path.join(ROOT, "ui", "index.html"))


@app.get("/state")
def state():
    now = time.time()
    with lib.lock:
        items = [{**i, "elapsed": now - i["began"] if i["state"] == "work" else 0} for i in lib.items.values()]
        for i in items:  # the engine changes phase between two progress calls
            if i["state"] == "work" and i["progress"] and i["phase"] != "save":
                i["phase"] = worker.engine.phase
        return {"app": "diqqa", "version": VERSION, "out": lib.out, "pace": lib.pace, "maxSide": MAX_SIDE, "drawSide": DRAW_SIDE, "update": updater.found, "news": NEWS, "fix": pack.info(), "items": items}


@app.get("/gpu")
def gpu():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,driver_version,compute_cap", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=5, creationflags=HIDDEN).stdout.splitlines()[0].split(", ")
        name = re.sub(r"^NVIDIA (GeForce )?", "", r[0])
        return {"name": name, "total": int(r[1]), "used": int(r[2]), "problem": unfit(name, int(r[1]), r[3], float(r[4]))}
    except Exception:
        return {"name": None, "problem": "مش لاقي كارت NVIDIA على الجهاز ده، والبرنامج مش بيرسم من غيره. لو الكارت موجود، نزّل تعريفه من موقع NVIDIA."}


def unfit(name, total, driver, cap):
    """Why this card cannot draw, or None. The bundled CUDA 13 needs a Turing card (7.5) and a 580 driver."""
    if cap < 7.5:
        return f"كارت {name} قديم على البرنامج. محتاج GTX 1660 أو RTX 2060 أو أحدث."
    if int(driver.split(".")[0]) < 580:
        return f"تعريف كارت الشاشة قديم ({driver}). حدّثه من برنامج NVIDIA App وافتح دِقّة تاني."
    if total < 5500:
        return f"كارت {name} ذاكرته {total / 1024:.0f} جيجا، والبرنامج محتاج 6. ممكن يقف في النص."


@app.post("/add")
async def add(req: Request, name: str = "image"):
    data = await req.body()

    def read():
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        if img.mode in ("RGBA", "LA", "P"):  # transparent parts become white
            img = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
        return img.convert("RGB")
    try:
        img = read()
    except Exception:
        raise HTTPException(400, "الملف ده مش بيفتح كصورة. جرّب JPG أو PNG أو WebP أو TIFF.")
    if min(img.size) < MIN_SIDE:
        raise HTTPException(400, f"الصورة صغيرة أوي. أقل ضلع لازم يكون {MIN_SIDE} بكسل.")
    if max(img.size) > MAX_SIDE / 1.2:
        raise HTTPException(400, f"الصورة كبيرة أصلًا ({img.width}×{img.height}). أكبر ناتج عندنا {MAX_SIDE} بكسل.")
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.splitext(name)[0]).strip(" .")[:80] or "image"
    it = {"id": uuid.uuid4().hex[:12], "name": clean, "w": img.width, "h": img.height, "state": "draft", "added": time.time()}
    os.makedirs(os.path.join(DATA, it["id"]))
    img.save(file_of(it, "source.png"), compress_level=1)
    ImageOps.fit(img, (144, 144), Image.LANCZOS, centering=(0.5, 0.4)).save(file_of(it, "thumb.jpg"), quality=88)
    with lib.lock:
        lib.items[it["id"]] = it
        lib.save()
    to_scan.put(it["id"])
    return it


@app.post("/item/{id}/start")
def start(id: str, scale: float, mode: str, detail: float, format: str):
    it = lib.get(id)
    if mode not in ("design", "fast") or format not in ("png", "jpg") or scale not in (2, 4) or not 0.1 <= detail <= 0.6:
        raise HTTPException(400, "إعدادات غير معروفة.")
    with lib.lock:
        if it["state"] in ("wait", "work"):
            raise HTTPException(409, "الصورة دي في الدور أصلًا.")
        if busy(it):
            raise HTTPException(409, "استنى لما الحتة تخلص، أو وقّفها.")
        lib.update(it, touch=None, edits=[], state="wait", error=None, queued=time.time(), options={"scale": scale, "mode": mode, "detail": detail, "format": format})
        worker.queue.put(id)
    return it


@app.post("/item/{id}/stop")
def halt(id: str):
    it = lib.get(id)
    with lib.lock:
        if it["state"] == "wait":
            lib.update(it, state="draft")
        elif (it.get("touch") or {}).get("state") == "wait":
            it["touch"] = None
        elif worker.current == id:
            worker.stop.set()
    return {}


@app.post("/item/{id}/remove")
def remove(id: str):
    """Out of the list, with our own copy of the source. The finished picture stays in its folder."""
    it = lib.get(id)
    with lib.lock:
        if it["state"] == "work" or busy(it):
            raise HTTPException(409, "وقّف الصورة الأول.")
        del lib.items[id]
        lib.save()
    shutil.rmtree(os.path.join(DATA, it["id"]), ignore_errors=True)
    return {}


busy = lambda it: (it.get("touch") or {}).get("state") in ("wait", "work")
EDGE = 880  # the longest side of a part, in pixels of the finished picture


@app.post("/item/{id}/touch")
def touch(id: str, x: float, y: float, w: float, h: float):
    it = lib.get(id)
    with lib.lock:
        if it["state"] != "done" or busy(it):
            raise HTTPException(409, "الصورة مشغولة دلوقتي.")
        if not (0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0):
            raise HTTPException(400, "حدد حتة جوه الصورة.")
        w, h = min(w, 1 - x, EDGE / it["rw"]), min(h, 1 - y, EDGE / it["rh"])
        t = it["touch"] = {"state": "wait", "box": [x, y, w, h], "progress": 0, "left": None, "v": uuid.uuid4().hex[:8]}
        worker.queue.put((id, t))
    return {}


@app.post("/item/{id}/fix")
async def mend(id: str, req: Request, words: str = ""):
    """The body is a picture of the marks: painted where something is wrong, clear elsewhere."""
    it, data = lib.get(id), await req.body()
    if pack.state != "ready":
        raise HTTPException(409, "ملفات «صلّح» لسه ما نزلتش.")
    try:
        mask = Image.open(io.BytesIO(data)).convert("RGBA").getchannel("A")
        box = mask.point(lambda v: 255 * (v > 100)).getbbox()
        assert box and max(mask.size) <= 4096
    except Exception:
        raise HTTPException(400, "لوّن على الحتة الغلط الأول.")
    with lib.lock:
        if it["state"] != "done" or busy(it):
            raise HTTPException(409, "الصورة مشغولة دلوقتي.")
        W, H = mask.size
        mask.save(file_of(it, "mask.png"))
        t = it["touch"] = {"state": "wait", "fix": True, "words": words[:300], "box": [box[0] / W, box[1] / H, (box[2] - box[0]) / W, (box[3] - box[1]) / H],
                           "progress": 0, "left": None, "v": uuid.uuid4().hex[:8]}
        worker.queue.put((id, t))
    return {}


@app.post("/pack/start")
def pack_start():
    pack.start()
    return {}


@app.post("/pack/stop")
def pack_stop():
    pack.cancel()
    return {}


@app.post("/item/{id}/touch/drop")
def touch_drop(id: str):
    it = lib.get(id)
    with lib.lock:
        if not busy(it):
            it["touch"] = None
    return {}


@app.post("/item/{id}/touch/keep")
def touch_keep(id: str, n: int):
    """Puts the chosen drawing into the finished picture, and keeps what was there."""
    it = lib.get(id)
    with lib.lock:
        t = it.get("touch") or {}
        if t.get("state") != "ready" or n not in (0, 1, 2):
            raise HTTPException(409, "النسخ دي مش موجودة. ارسمها من جديد.")
        out, edits = result_of(it), it.get("edits") or []
        with Image.open(file_of(it, f"touch{n}.png")) as im:
            new = im.convert("RGB")
        a, b = t["at"]
        old = {"file": f"undo_{uuid.uuid4().hex[:8]}.png", "at": [a, b]}
        out.crop((a, b, a + new.width, b + new.height)).save(file_of(it, old["file"]), compress_level=1)
        out.paste(new, (a, b))
        write(out, it["path"])
        lib.update(it, touch=None, edits=edits + [old], finished=time.time(), bytes=os.path.getsize(it["path"]))
    return {}


@app.post("/item/{id}/undo")
def undo(id: str):
    it = lib.get(id)
    with lib.lock:
        if busy(it) or not it.get("edits"):
            raise HTTPException(409, "مفيش تعديل يترجع فيه دلوقتي.")
        *rest, e = it["edits"]
        out = result_of(it)
        with Image.open(file_of(it, e["file"])) as im:
            out.paste(im.convert("RGB"), tuple(e["at"]))
        write(out, it["path"])
        os.remove(file_of(it, e["file"]))
        lib.update(it, touch=None, edits=rest, finished=time.time(), bytes=os.path.getsize(it["path"]))
    return {}


@app.get("/item/{id}/{what}")
def picture(id: str, what: str):
    it = lib.get(id)
    path = {"source": file_of(it, "source.png"), "thumb": file_of(it, "thumb.jpg"), "result": it.get("path"),
            **{f"touch{n}": file_of(it, f"touch{n}.png") for n in range(4)}}.get(what)
    if not path or not os.path.exists(path):
        raise HTTPException(404, "الملف مش موجود. ممكن يكون اتنقل أو اتمسح.")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})


@app.post("/item/{id}/reveal")
def reveal(id: str):
    p = lib.get(id).get("path")
    if not p or not os.path.exists(p):
        raise HTTPException(404, "الصورة مش في مكانها. ممكن تكون اتنقلت أو اتمسحت.")
    subprocess.Popen(f'explorer /select,"{p}"')
    return {}


@app.post("/update")
def update_now():
    with lib.lock:
        if worker.current or any(i["state"] == "wait" or busy(i) for i in lib.items.values()):
            raise HTTPException(409, "فيه صورة شغالة. التحديث هينزل لوحده لما تخلص وتقفل البرنامج.")
        if not updater.install(True):
            raise HTTPException(409, "ملف التحديث مش سليم. البرنامج هيجيبه تاني بعد شوية.")
    threading.Timer(1, leave).start()
    return {}


def leave():
    if edge:
        edge.terminate()  # our own window only: it has its own profile
    os._exit(0)


@app.post("/folder/open")
def folder_open():
    os.makedirs(lib.out, exist_ok=True)
    subprocess.Popen(["explorer", lib.out])
    return {}


@app.post("/folder/choose")
def folder_choose():
    code = ("import sys,tkinter as t;from tkinter import filedialog as f;r=t.Tk();r.withdraw();r.attributes('-topmost',1);"
            "sys.stdout.buffer.write(f.askdirectory(parent=r,initialdir=sys.argv[1]).encode('utf-8'))")
    exe = os.path.join(os.path.dirname(sys.executable), "python.exe")
    p = subprocess.run([exe, "-I", "-c", code, lib.out], capture_output=True, creationflags=HIDDEN).stdout.decode("utf-8")
    if p:
        with lib.lock:
            lib.out = os.path.normpath(p)
            lib.save()
    return {"out": lib.out}


# ---------------------------------------------------------------- the window
def window():
    url = f"http://127.0.0.1:{PORT}/"
    for exe in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if os.path.exists(exe):
            return subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={os.path.join(HOME, 'window')}", "--window-size=1440,920",
                                     "--no-first-run", "--no-default-browser-check", "--disable-background-mode", "--disable-extensions"])
    os.startfile(url)


def running(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/state", timeout=1) as r:
            return json.load(r).get("app") == "diqqa"
    except Exception:
        return False


def free(port):
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


edge = None


def main():
    global PORT, edge
    for PORT in range(PORT, PORT + 10):  # another program may hold the usual one
        if running(PORT):
            return window()
        if free(PORT):
            break
    worker.start()
    updater.start()
    pack.resume()
    threading.Thread(target=scout, daemon=True).start()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    if "--no-window" in sys.argv:
        srv.run()
        return
    threading.Thread(target=srv.run, daemon=True).start()
    while not srv.started:
        time.sleep(0.1)
    w = edge = window()
    if w:
        w.wait()
        # Edge may hand the window to another process and leave; it holds this file for as long as the window is open
        held, gone = os.path.join(HOME, "window", "lockfile"), 0
        while gone < 5:
            time.sleep(1)
            gone = 0 if os.path.exists(held) else gone + 1
    else:
        threading.Event().wait()
    pack.stop.set()
    updater.install(False)
    os._exit(0)


if __name__ == "__main__":
    main()
