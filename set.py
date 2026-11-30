"""
.set dili çalıştırıcısı - sürüm 3.1
create:app, tp tanımları, get ad get, kütüphane desteği.
Kullanım: setrun dosya.set
"""
import os
import re
import sys
import json
import time
import shutil
import operator
import importlib.util
import subprocess
import urllib.parse
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(BASE_DIR, "cache")
APPS_DIR = os.path.join(BASE_DIR, "apps")
VERSION = "3.1"

APP_KEYS = {"app-on-name", "app-run", "app-place",
            "app-version", "app-author", "app-desc"}

TP_RE = re.compile(r"^([A-Za-z_]\w*)\s+tp\s*:\s*(.+?)\s*$")
CREATE_APP_RE = re.compile(r"^create\s*:\s*app\s*$")
PROP_RE = re.compile(r"^([A-Za-z][\w-]*)\s*:\s*(.*?)\s*$")
GET_TEXT_RE = re.compile(r"^get\s+([A-Za-z_]\w*)\s+get$")
WIN_BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]')
NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


# ================= HATALAR VE KONTROL SİNYALLERİ =================

class SetError(Exception):
    def __init__(self, message, line=None):
        super().__init__(message)
        self.line = line


class _StopLoop(Exception):
    pass


class _Return(Exception):
    def __init__(self, value):
        self.value = value


class _Exit(Exception):
    pass


# ================= TOKENLEŞTİRME =================

NUM_RE = re.compile(r"\d+(?:\.\d+)?")
STR_RE = re.compile(r'"(?:[^"\\]|\\.)*"')
ID_RE = re.compile(r"[A-Za-z_\u00C0-\u024F][A-Za-z_0-9\u00C0-\u024F]*")
OP_RE = re.compile(r"==|!=|<=|>=|[-+*/%()<>,=]")

KEYWORDS = {"print", "set", "input", "import", "if", "else", "loop", "while",
            "func", "end", "return", "stop", "exit", "and", "or", "not"}
CMP_OPS = ("==", "!=", "<", ">", "<=", ">=")
_CMP = {"<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge,
        "==": operator.eq, "!=": operator.ne}


def unescape(s):
    return (s.replace("\\n", "\n").replace("\\t", "\t")
             .replace('\\"', '"').replace("\\\\", "\\"))


def unquote(s):
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return s[1:-1]
    return s


def tokenize(text, lineno):
    tokens = []
    i = 0
    while i < len(text):
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if c == "#":
            break
        for kind, rx in (("num", NUM_RE), ("str", STR_RE), ("id", ID_RE), ("op", OP_RE)):
            m = rx.match(text, i)
            if m:
                raw = m.group(0)
                if kind == "num":
                    value = float(raw) if "." in raw else int(raw)
                elif kind == "str":
                    value = unescape(raw[1:-1])
                else:
                    value = raw
                tokens.append((kind, value))
                i = m.end()
                break
        else:
            raise SetError(f"tanınmayan karakter: '{c}'", lineno)
    return tokens


# ================= İFADE AYRIŞTIRICI =================

class ExprParser:
    def __init__(self, tokens, line):
        self.tokens = tokens
        self.pos = 0
        self.line = line

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else (None, None)

    def advance(self):
        tok = self.peek()
        self.pos += 1
        return tok

    def at_end(self):
        return self.pos >= len(self.tokens)

    def fail(self, msg):
        raise SetError(msg, self.line)

    def is_op(self, value):
        return self.peek() == ("op", value)

    def is_kw(self, value):
        return self.peek() == ("id", value)

    def done(self):
        if not self.at_end():
            self.fail("fazla ifade var")

    def parse_single(self):
        node = self.parse_or()
        self.done()
        return node

    def parse_list(self, closer=None):
        items = []
        if closer and self.is_op(closer):
            self.advance()
            return items
        while True:
            items.append(self.parse_or())
            if self.is_op(","):
                self.advance()
                continue
            break
        if closer:
            if not self.is_op(closer):
                self.fail(f"'{closer}' bekleniyordu")
            self.advance()
        return items

    def parse_or(self):
        left = self.parse_and()
        while self.is_kw("or"):
            self.advance()
            left = ("bin", "or", left, self.parse_and())
        return left

    def parse_and(self):
        left = self.parse_not()
        while self.is_kw("and"):
            self.advance()
            left = ("bin", "and", left, self.parse_not())
        return left

    def parse_not(self):
        if self.is_kw("not"):
            self.advance()
            return ("not", self.parse_not())
        return self.parse_cmp()

    def parse_cmp(self):
        left = self.parse_add()
        while self.peek()[0] == "op" and self.peek()[1] in CMP_OPS:
            op = self.advance()[1]
            left = ("bin", op, left, self.parse_add())
        return left

    def parse_add(self):
        left = self.parse_mul()
        while self.peek()[0] == "op" and self.peek()[1] in ("+", "-"):
            op = self.advance()[1]
            left = ("bin", op, left, self.parse_mul())
        return left

    def parse_mul(self):
        left = self.parse_unary()
        while self.peek()[0] == "op" and self.peek()[1] in ("*", "/", "%"):
            op = self.advance()[1]
            left = ("bin", op, left, self.parse_unary())
        return left

    def parse_unary(self):
        if self.is_op("-"):
            self.advance()
            return ("neg", self.parse_unary())
        return self.parse_primary()

    def parse_primary(self):
        kind, value = self.peek()

        # get ad get -> tp ile tanımlanan kaynağı indirir, yerel yolunu verir
        if (kind == "id" and value == "get" and self.pos + 2 < len(self.tokens)
                and self.tokens[self.pos + 1][0] == "id"
                and self.tokens[self.pos + 2] == ("id", "get")):
            name = self.tokens[self.pos + 1][1]
            self.pos += 3
            return ("getres", name)

        if kind in ("num", "str"):
            self.advance()
            return ("lit", value)
        if kind == "id":
            if value in KEYWORDS:
                self.fail(f"'{value}' burada kullanılamaz")
            self.advance()
            if value in ("dogru", "true"):
                return ("lit", True)
            if value in ("yanlis", "false"):
                return ("lit", False)
            if self.is_op("("):
                self.advance()
                return ("call", value, self.parse_list(")"))
            return ("var", value)
        if self.is_op("("):
            self.advance()
            inner = self.parse_or()
            if not self.is_op(")"):
                self.fail("')' bekleniyordu")
            self.advance()
            return inner
        self.fail("ifade bekleniyordu")


def parse_args_tail(tokens, ln):
    if not tokens:
        return []
    p = ExprParser(tokens, ln)
    items = p.parse_list()
    p.done()
    return items


# ================= BLOK AYRIŞTIRICI =================

def parse_program(lines):
    body, idx = parse_block(lines, 0)
    if idx < len(lines):
        ln, toks = lines[idx]
        raise SetError(f"fazladan '{toks[0][1]}'", ln)
    return body


def parse_block(lines, idx):
    body = []
    while idx < len(lines):
        ln, toks = lines[idx]
        if toks[0] in (("id", "end"), ("id", "else")):
            return body, idx
        node, idx = parse_statement(lines, idx)
        body.append(node)
    return body, idx


def expect_end(lines, idx, start, kw):
    if idx >= len(lines):
        raise SetError(f"'{kw}' bloğu için 'end' eksik", start)
    ln, toks = lines[idx]
    if toks != [("id", "end")]:
        raise SetError(f"'{kw}' bloğu 'end' ile bitmeli", ln)
    return idx + 1


def parse_value(raw):
    """app ayarı değeri: get ad get ya da düz metin."""
    m = GET_TEXT_RE.match(raw.strip())
    if m:
        return ("getres", m.group(1))
    return ("text", unquote(raw))


def parse_app(lines, idx):
    ln0 = lines[idx][0]
    props = {}
    j = idx + 1
    while True:
        if j >= len(lines):
            raise SetError("'create:app' bloğu için 'end' eksik", ln0)
        ln, toks = lines[j]
        if toks == [("id", "end")]:
            break
        if toks[0][0] != "prop":
            raise SetError("app ayarı bekleniyordu (ör: app-on-name:Adı)", ln)
        key, value = toks[0][1], toks[1][1]
        if key not in APP_KEYS:
            raise SetError(f"bilinmeyen app ayarı: {key}", ln)
        props[key] = parse_value(value)
        j += 1
    if "app-on-name" not in props:
        raise SetError("create:app için app-on-name zorunlu", ln0)
    return ("app", ln0, props), j + 1


def parse_statement(lines, idx):
    ln, toks = lines[idx]
    kind, kw = toks[0]

    if kind == "tp":
        return ("tp", ln, kw, unquote(toks[1][1])), idx + 1

    if kind == "appstart":
        return parse_app(lines, idx)

    if kind != "id":
        raise SetError("komut bekleniyordu", ln)
    rest = toks[1:]

    if kw == "print":
        return ("print", ln, parse_args_tail(rest, ln)), idx + 1

    if kw == "set":
        if len(rest) < 3 or rest[0][0] != "id" or rest[1] != ("op", "="):
            raise SetError("kullanım: set isim = ifade", ln)
        expr = ExprParser(rest[2:], ln).parse_single()
        return ("set", ln, rest[0][1], expr), idx + 1

    if kw == "input":
        if not rest or rest[0][0] != "id":
            raise SetError("kullanım: input isim [ifade]", ln)
        prompt = ExprParser(rest[1:], ln).parse_single() if len(rest) > 1 else None
        return ("input", ln, rest[0][1], prompt), idx + 1

    if kw == "import":
        if len(rest) != 1 or rest[0][0] not in ("id", "str"):
            raise SetError("kullanım: import kutuphane", ln)
        return ("import", ln, rest[0][1]), idx + 1

    if kw == "get" and len(rest) == 2 and rest[0][0] == "id" and rest[1] == ("id", "get"):
        return ("getstmt", ln, rest[0][1]), idx + 1

    if kw in ("if", "while"):
        cond = ExprParser(rest, ln).parse_single()
        body, j = parse_block(lines, idx + 1)
        else_body = []
        if kw == "if" and j < len(lines) and lines[j][1] == [("id", "else")]:
            else_body, j = parse_block(lines, j + 1)
        j = expect_end(lines, j, ln, kw)
        if kw == "if":
            return ("if", ln, cond, body, else_body), j
        return ("while", ln, cond, body), j

    if kw == "loop":
        count = ExprParser(rest, ln).parse_single()
        body, j = parse_block(lines, idx + 1)
        j = expect_end(lines, j, ln, kw)
        return ("loop", ln, count, body), j

    if kw == "func":
        if not rest or rest[0][0] != "id" or any(t[0] != "id" for t in rest[1:]):
            raise SetError("kullanım: func isim parametre1 parametre2 ...", ln)
        params = [t[1] for t in rest[1:]]
        body, j = parse_block(lines, idx + 1)
        j = expect_end(lines, j, ln, kw)
        return ("func", ln, rest[0][1], params, body), j

    if kw == "return":
        value = ExprParser(rest, ln).parse_single() if rest else None
        return ("return", ln, value), idx + 1

    if kw in ("stop", "exit"):
        if rest:
            raise SetError(f"'{kw}' tek başına kullanılır", ln)
        return (kw, ln), idx + 1

    if kw in KEYWORDS:
        raise SetError(f"'{kw}' burada kullanılamaz", ln)

    if rest and rest[0] == ("op", "("):
        p = ExprParser(rest[1:], ln)
        args = p.parse_list(")")
        p.done()
    else:
        args = parse_args_tail(rest, ln)
    return ("call", ln, kw, args), idx + 1


# ================= YARDIMCILAR =================

def clean_name(name):
    """Windows dosya adına uygun hale getirir."""
    safe = WIN_BAD_CHARS.sub("_", name).strip(" .")
    if not safe:
        raise SetError("app-on-name geçersiz: boş ya da sadece özel karakter")
    return safe[:80]


def batch_text(s):
    """Bir .cmd dosyasında güvenle yazılabilecek metin üretir."""
    return s.replace("%", "%%").replace('"', "'")


def display(v):
    if isinstance(v, bool):
        return "dogru" if v else "yanlis"
    if v is None:
        return ""
    return str(v)


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise SetError(f"sayı bekleniyordu, bulunan: {display(v)}")
    return v


# ================= YERLEŞİK FONKSİYONLAR =================

def _b_create(a):
    open(str(a[0]), "w", encoding="utf-8").close()


def _b_write(a):
    with open(str(a[0]), "a", encoding="utf-8") as f:
        f.write(" ".join(display(x) for x in a[1:]) + "\n")


def _b_read(a):
    with open(str(a[0]), encoding="utf-8") as f:
        return f.read()


def _b_delete(a):
    os.remove(str(a[0]))


def _b_wait(a):
    time.sleep(float(a[0]))


def _b_sayi(a):
    try:
        return float(a[0]) if "." in str(a[0]) else int(a[0])
    except ValueError:
        raise SetError(f"sayıya çevrilemedi: {display(a[0])}")


BUILTINS = {
    "create": _b_create,
    "write": _b_write,
    "read": _b_read,
    "delete": _b_delete,
    "wait": _b_wait,
    "uzunluk": lambda a: len(a[0]),
    "metin": lambda a: display(a[0]),
    "sayi": _b_sayi,
    "mutlak": lambda a: abs(_num(a[0])),
}


# ================= ÇALIŞTIRICI =================

class Interpreter:
    def __init__(self):
        self.globals = {}
        self.env = self.globals
        self.functions = {}
        self.libs = {}
        self.loaded = set()
        self.tp = {}
        self.line = 0
        try:
            self.load_library("kutuphane", required=False)
        except SetError as e:
            print(f"Uyarı: {e}")

    # ---- kütüphane ----
    def load_library(self, name, required=True):
        if name.endswith(".py"):
            name = name[:-3]
        if name in self.loaded:
            return
        path = os.path.join(BASE_DIR, name + ".py")
        if not os.path.exists(path):
            if required:
                raise SetError(f"kütüphane bulunamadı: {name}.py")
            return
        try:
            spec = importlib.util.spec_from_file_location(f"setlib_{name}", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except Exception as e:
            raise SetError(f"kütüphane yüklenemedi ({name}): {e}")
        self.libs.update(getattr(module, "KOMUTLAR", {}))
        self.loaded.add(name)

    # ---- indirme / get ----
    def download(self, url):
        os.makedirs(CACHE_DIR, exist_ok=True)
        fname = os.path.basename(urllib.parse.urlparse(url).path) or "dosya"
        dest = os.path.join(CACHE_DIR, fname)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "set-dili"})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = r.read()
        except Exception as e:
            raise SetError(f"indirilemedi ({url}): {e}")
        with open(dest, "wb") as f:
            f.write(data)
        return dest

    def fetch(self, name):
        if name not in self.tp:
            raise SetError(f"'{name}' için tp tanımlı değil")
        src = self.tp[name]
        if src.startswith(("http://", "https://")):
            return self.download(src)
        if os.path.exists(src):
            return os.path.abspath(src)
        raise SetError(f"'{name}' yerel dosya bulunamadı: {src}")

    # ---- fonksiyon çağrısı ----
    def call(self, name, args):
        if name in self.functions:
            params, body = self.functions[name]
            if len(args) != len(params):
                raise SetError(f"'{name}' {len(params)} parametre bekliyor, {len(args)} verildi")
            saved_env, saved_line = self.env, self.line
            self.env = dict(zip(params, args))
            try:
                self.run_block(body)
                return None
            except _Return as r:
                return r.value
            finally:
                self.env, self.line = saved_env, saved_line
        if name in self.libs:
            return self.libs[name](args)
        if name in BUILTINS:
            return BUILTINS[name](args)
        raise SetError(f"bilinmeyen komut veya fonksiyon: {name}")

    # ---- ifade değerlendirme ----
    def eval(self, node):
        kind = node[0]
        if kind == "lit":
            return node[1]
        if kind == "var":
            if node[1] in self.env:
                return self.env[node[1]]
            if node[1] in self.globals:
                return self.globals[node[1]]
            raise SetError(f"tanımsız değişken: {node[1]}")
        if kind == "neg":
            return -_num(self.eval(node[1]))
        if kind == "not":
            return not bool(self.eval(node[1]))
        if kind == "call":
            return self.call(node[1], [self.eval(a) for a in node[2]])
        if kind == "getres":
            return self.fetch(node[1])
        if kind == "bin":
            return self._binary(node)
        raise SetError("bilinmeyen ifade")

    def _binary(self, node):
        op = node[1]
        if op == "and":
            return bool(self.eval(node[2])) and bool(self.eval(node[3]))
        if op == "or":
            return bool(self.eval(node[2])) or bool(self.eval(node[3]))

        a = self.eval(node[2])
        b = self.eval(node[3])

        if op in _CMP:
            try:
                return _CMP[op](a, b)
            except TypeError:
                raise SetError("bu iki değer karşılaştırılamaz")
        if op == "+":
            if isinstance(a, str) or isinstance(b, str):
                return display(a) + display(b)
            return _num(a) + _num(b)
        if op == "-":
            return _num(a) - _num(b)
        if op == "*":
            return _num(a) * _num(b)
        if op == "/":
            a, b = _num(a), _num(b)
            if b == 0:
                raise SetError("sıfıra bölme yapılamaz")
            if isinstance(a, int) and isinstance(b, int) and a % b == 0:
                return a // b
            return a / b
        if op == "%":
            return _num(a) % _num(b)
        raise SetError(f"bilinmeyen işlem: {op}")

    # ---- uygulama oluşturma ----
    def make_app(self, props):
        def val(key, default=""):
            if key not in props:
                return default
            node = props[key]
            if node[0] == "getres":
                return self.fetch(node[1])
            return node[1]

        name = str(val("app-on-name")).strip()
        if not name:
            raise SetError("app-on-name boş olamaz")
        safe = clean_name(name)

        run_file = str(val("app-run")).strip()
        if run_file:
            run_file = os.path.abspath(os.path.expanduser(run_file))
            if not os.path.isfile(run_file):
                raise SetError(f"app-run dosyası bulunamadı: {run_file}")
            if '"' in run_file:
                raise SetError("app-run yolunda tırnak işareti olamaz")

        place = (str(val("app-place", "desktop")).strip().lower()) or "desktop"
        if place not in ("desktop", "start"):
            raise SetError("app-place 'desktop' veya 'start' olmalı")

        desc = str(val("app-desc")).strip()

        folder = os.path.join(APPS_DIR, safe)
        os.makedirs(folder, exist_ok=True)

        # başlatıcı (.cmd): Türkçe Windows için mbcs kodlaması
        setpy = os.path.join(BASE_DIR, "set.py")
        lines = [
            "@echo off",
            f"title {batch_text(name)}",
            'cd /d "%~dp0"',
        ]
        if run_file:
            lines.append(f'where python >nul 2>&1 && (python "{setpy}" "{run_file}") '
                         f'|| (py "{setpy}" "{run_file}")')
        else:
            lines.append(f"echo {batch_text(name)} uygulamasi hazir")
        lines.append("pause")

        cmd_path = os.path.join(folder, safe + ".cmd")
        with open(cmd_path, "w", encoding="mbcs", errors="replace") as f:
            f.write("\r\n".join(lines) + "\r\n")

        # bilgi dosyası
        info = {
            "app-on-name": name,
            "app-version": str(val("app-version")),
            "app-author": str(val("app-author")),
            "app-desc": desc,
            "app-run": run_file,
            "app-place": place,
        }
        with open(os.path.join(folder, "app.json"), "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=2)

        # kısayol: PowerShell klasörü bulup oluşturur (kodlama sorunu olmaz)
        env = dict(os.environ,
                   SET_PLACE="Desktop" if place == "desktop" else "Programs",
                   SET_NAME=safe + ".lnk",
                   SET_TARGET=cmd_path,
                   SET_WD=folder,
                   SET_DESC=desc)
        ps = ("$d=[Environment]::GetFolderPath($env:SET_PLACE);"
              "if(-not $d){exit 2};"
              "$s=(New-Object -ComObject WScript.Shell)"
              ".CreateShortcut((Join-Path $d $env:SET_NAME));"
              "$s.TargetPath=$env:SET_TARGET;"
              "$s.WorkingDirectory=$env:SET_WD;"
              "$s.Description=$env:SET_DESC;"
              "$s.Save();"
              "if(-not (Test-Path (Join-Path $d $env:SET_NAME))){exit 3}")
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                            "-Command", ps],
                           env=env, capture_output=True, **NO_WINDOW)
        if r.returncode != 0:
            err = r.stderr.decode("mbcs", errors="replace").strip()
            raise SetError(f"kısayol oluşturulamadı (kod {r.returncode}) {err}")

        print(f"Uygulama oluşturuldu: {name}")
        print(f"  Klasör : {folder}")
        print(f"  Kısayol: {'Masaüstü' if place == 'desktop' else 'Başlat menüsü'}")

    # ---- komut çalıştırma ----
    def run_block(self, body):
        for node in body:
            self.run_node(node)

    def run_node(self, node):
        kind, self.line = node[0], node[1]

        if kind == "print":
            print(" ".join(display(self.eval(e)) for e in node[2]))
        elif kind == "set":
            self.env[node[2]] = self.eval(node[3])
        elif kind == "input":
            prompt = display(self.eval(node[3])) if node[3] is not None else ""
            self.env[node[2]] = input(prompt)
        elif kind == "import":
            self.load_library(str(node[2]))
        elif kind == "call":
            self.call(node[2], [self.eval(a) for a in node[3]])
        elif kind == "tp":
            self.tp[node[2]] = node[3]
        elif kind == "getstmt":
            print(self.fetch(node[2]))
        elif kind == "app":
            self.make_app(node[2])
        elif kind == "if":
            self.run_block(node[3] if self.eval(node[2]) else node[4])
        elif kind == "while":
            while self.eval(node[2]):
                try:
                    self.run_block(node[3])
                except _StopLoop:
                    break
        elif kind == "loop":
            n = self.eval(node[2])
            if isinstance(n, bool) or not isinstance(n, int):
                raise SetError("loop sayısı tam sayı olmalı")
            for _ in range(n):
                try:
                    self.run_block(node[3])
                except _StopLoop:
                    break
        elif kind == "func":
            self.functions[node[2]] = (node[3], node[4])
        elif kind == "return":
            raise _Return(self.eval(node[2]) if node[2] is not None else None)
        elif kind == "stop":
            raise _StopLoop()
        elif kind == "exit":
            raise _Exit()

    def run_source(self, text):
        lines = []
        in_app = False
        for n, raw in enumerate(text.splitlines(), start=1):
            s = raw.strip()
            if not s or s.startswith("#"):
                continue

            if in_app:
                if s == "end":
                    lines.append((n, [("id", "end")]))
                    in_app = False
                else:
                    m = PROP_RE.match(s)
                    if not m:
                        raise SetError("app ayarı bekleniyordu (ör: app-on-name:Adı)", n)
                    lines.append((n, [("prop", m.group(1)), ("raw", m.group(2))]))
                continue

            m_tp = TP_RE.match(s)
            if m_tp:
                lines.append((n, [("tp", m_tp.group(1)), ("raw", m_tp.group(2))]))
            elif CREATE_APP_RE.match(s):
                lines.append((n, [("appstart", "create:app")]))
                in_app = True
            else:
                toks = tokenize(raw, n)
                if toks:
                    lines.append((n, toks))

        if in_app:
            raise SetError("'create:app' bloğu için 'end' eksik", len(text.splitlines()))

        program = parse_program(lines)
        self.run_block(program)


# ================= GİRİŞ =================

def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    if len(sys.argv) < 2:
        print(f".set v{VERSION}")
        print("Kullanım: setrun dosya.set")
        return 1

    path = sys.argv[1]
    if not os.path.isfile(path):
        print(f"Hata: dosya bulunamadı: {path}")
        return 1

    with open(path, encoding="utf-8") as f:
        source = f.read()

    interp = Interpreter()
    try:
        interp.run_source(source)
    except _Exit:
        pass
    except SetError as e:
        print(f"Hata (satır {e.line or interp.line}): {e}")
        return 1
    except (_StopLoop, _Return):
        print(f"Hata (satır {interp.line}): stop/return bu yerde kullanılamaz")
        return 1
    except Exception as e:
        print(f"Beklenmeyen hata (satır {interp.line}): {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
