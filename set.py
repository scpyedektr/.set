"""
.set dili çalıştırıcısı - sürüm 4.0
Listeler, sözlükler, for, elif, try/catch, sabitler, ### yorum blokları,
metin metotları, JSON, HTTP, after, assert, log, güvenli mod, pencere (GUI),
paket kurma, uygulama oluşturma ve kaldırma.
Kullanım: setrun dosya.set [--guvenli]
"""
import os
import re
import sys
import json
import time
import shutil
import datetime
import operator
import importlib.util
import subprocess
import urllib.parse
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(BASE_DIR, "cache")
APPS_DIR = os.path.join(BASE_DIR, "apps")
PACKAGE_DIR = os.path.join(BASE_DIR, "paketler")
LOG_DIR = os.path.join(BASE_DIR, "logs")
PACKAGE_BASE = "https://raw.githubusercontent.com/scpyedektr/.set/refs/heads/main/paketler/"
VERSION = "4.0"

APP_KEYS = {"app-on-name", "app-run", "app-place",
            "app-version", "app-author", "app-desc"}

TP_RE = re.compile(r"^([A-Za-z_]\w*)\s+tp\s*:\s*(.+?)\s*$")
CREATE_APP_RE = re.compile(r"^create\s*:\s*app\s*$")
REMOVE_APP_RE = re.compile(r"^remove\s*:\s*app\s+(.+?)\s*$")
PROP_RE = re.compile(r"^([A-Za-z][\w-]*)\s*:\s*(.*?)\s*$")
GET_TEXT_RE = re.compile(r"^get\s+([A-Za-z_]\w*)\s+get$")
WIN_BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]')
NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}

# Güvenli modda (--guvenli) çalışmayan işlemler
DANGEROUS = {"create", "write", "delete", "http_get", "json_yaz",
             "paket_kur", "remove_app"}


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
OP_RE = re.compile(r"==|!=|<=|>=|[-+*/%()<>,=\[\]{}.:]")

KEYWORDS = {"print", "set", "input", "import", "if", "elif", "else", "end",
            "loop", "while", "for", "in", "try", "catch", "func", "return",
            "stop", "exit", "and", "or", "not", "const", "assert", "after"}
CMP_OPS = ("==", "!=", "<", ">", "<=", ">=")
_CMP = {"<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge,
        "==": operator.eq, "!=": operator.ne}
TERMINATORS = {("id", "end"), ("id", "else"), ("id", "elif"), ("id", "catch")}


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

    def parse_pairs(self):
        pairs = []
        if self.is_op("}"):
            self.advance()
            return pairs
        while True:
            key = self.parse_or()
            if not self.is_op(":"):
                self.fail("':' bekleniyordu")
            self.advance()
            value = self.parse_or()
            pairs.append((key, value))
            if self.is_op(","):
                self.advance()
                continue
            break
        if not self.is_op("}"):
            self.fail("'}' bekleniyordu")
        self.advance()
        return pairs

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
        return self.parse_postfix()

    def parse_postfix(self):
        node = self.parse_atom()
        while True:
            if self.is_op("["):
                self.advance()
                key = self.parse_or()
                if not self.is_op("]"):
                    self.fail("']' bekleniyordu")
                self.advance()
                node = ("index", node, key)
            elif self.is_op("."):
                self.advance()
                kind, name = self.advance()
                if kind != "id":
                    self.fail("metot adı bekleniyordu")
                if not self.is_op("("):
                    self.fail("metottan sonra '(' bekleniyordu")
                self.advance()
                node = ("method", node, name, self.parse_list(")"))
            else:
                break
        return node

    def parse_atom(self):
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
        if self.is_op("["):
            self.advance()
            return ("list", self.parse_list("]"))
        if self.is_op("{"):
            self.advance()
            return ("dict", self.parse_pairs())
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
        if toks[0] in TERMINATORS:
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

    if kind == "rmapp":
        return ("rmapp", ln, unquote(toks[1][1])), idx + 1

    if kind != "id":
        raise SetError("komut bekleniyordu", ln)
    rest = toks[1:]

    # liste.ekle(3)  veya  d["x"]  gibi ifade ile başlayan satır
    if rest and rest[0] in (("op", "."), ("op", "[")):
        return ("exprstmt", ln, ExprParser(toks, ln).parse_single()), idx + 1

    if kw == "print":
        return ("print", ln, parse_args_tail(rest, ln)), idx + 1

    if kw == "set":
        if ("op", "=") not in rest:
            raise SetError("kullanım: set isim = ifade", ln)
        eq = rest.index(("op", "="))
        target = ExprParser(rest[:eq], ln).parse_single()
        if target[0] not in ("var", "index"):
            raise SetError("atama hedefi geçersiz", ln)
        expr = ExprParser(rest[eq + 1:], ln).parse_single()
        return ("set", ln, target, expr), idx + 1

    if kw == "const":
        if len(rest) < 3 or rest[0][0] != "id" or rest[1] != ("op", "="):
            raise SetError("kullanım: const isim = ifade", ln)
        expr = ExprParser(rest[2:], ln).parse_single()
        return ("const", ln, rest[0][1], expr), idx + 1

    if kw == "input":
        if not rest or rest[0][0] != "id":
            raise SetError("kullanım: input isim [ifade]", ln)
        prompt = ExprParser(rest[1:], ln).parse_single() if len(rest) > 1 else None
        return ("input", ln, rest[0][1], prompt), idx + 1

    if kw == "import":
        if len(rest) != 1 or rest[0][0] not in ("id", "str"):
            raise SetError("kullanım: import kutuphane  veya  import \"dosya.set\"", ln)
        return ("import", ln, rest[0][1]), idx + 1

    if kw == "get" and len(rest) == 2 and rest[0][0] == "id" and rest[1] == ("id", "get"):
        return ("getstmt", ln, rest[0][1]), idx + 1

    if kw == "assert":
        return ("assert", ln, parse_args_tail(rest, ln)), idx + 1

    if kw == "if":
        cond = ExprParser(rest, ln).parse_single()
        body, j = parse_block(lines, idx + 1)
        branches = [(cond, body)]
        else_body = []
        while j < len(lines):
            t_ln, t = lines[j]
            if t[0] == ("id", "elif"):
                c = ExprParser(t[1:], t_ln).parse_single()
                b, j = parse_block(lines, j + 1)
                branches.append((c, b))
            elif t == [("id", "else")]:
                else_body, j = parse_block(lines, j + 1)
                break
            else:
                break
        j = expect_end(lines, j, ln, "if")
        return ("if", ln, branches, else_body), j

    if kw == "while":
        cond = ExprParser(rest, ln).parse_single()
        body, j = parse_block(lines, idx + 1)
        j = expect_end(lines, j, ln, "while")
        return ("while", ln, cond, body), j

    if kw == "loop":
        count = ExprParser(rest, ln).parse_single()
        body, j = parse_block(lines, idx + 1)
        j = expect_end(lines, j, ln, "loop")
        return ("loop", ln, count, body), j

    if kw == "for":
        if len(rest) < 3 or rest[0][0] != "id" or rest[1] != ("id", "in"):
            raise SetError("kullanım: for eleman in liste", ln)
        seq = ExprParser(rest[2:], ln).parse_single()
        body, j = parse_block(lines, idx + 1)
        j = expect_end(lines, j, ln, "for")
        return ("for", ln, rest[0][1], seq, body), j

    if kw == "try":
        if rest:
            raise SetError("'try' yanında ifade olamaz", ln)
        body, j = parse_block(lines, idx + 1)
        cvar, cbody = None, None
        if j < len(lines) and lines[j][1][0] == ("id", "catch"):
            ctoks = lines[j][1]
            if len(ctoks) > 2 or (len(ctoks) == 2 and ctoks[1][0] != "id"):
                raise SetError("kullanım: catch  veya  catch hata_adi", lines[j][0])
            if len(ctoks) == 2:
                cvar = ctoks[1][1]
            cbody, j = parse_block(lines, j + 1)
        if cbody is None:
            raise SetError("'try' bloğunda 'catch' eksik", ln)
        j = expect_end(lines, j, ln, "try")
        return ("try", ln, body, cvar, cbody), j

    if kw == "after":
        delay = ExprParser(rest, ln).parse_single()
        body, j = parse_block(lines, idx + 1)
        j = expect_end(lines, j, ln, "after")
        return ("after", ln, delay, body), j

    if kw == "func":
        if not rest or rest[0][0] != "id" or any(t[0] != "id" for t in rest[1:]):
            raise SetError("kullanım: func isim parametre1 parametre2 ...", ln)
        params = [t[1] for t in rest[1:]]
        body, j = parse_block(lines, idx + 1)
        j = expect_end(lines, j, ln, "func")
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

def log_event(message):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(os.path.join(LOG_DIR, "set_log.txt"), "a", encoding="utf-8") as f:
            f.write(f"[{stamp}] {message}\n")
    except Exception:
        pass


def clean_name(name):
    """Windows dosya adına uygun hale getirir."""
    safe = WIN_BAD_CHARS.sub("_", name).strip(" .")
    if not safe:
        raise SetError("uygulama adı geçersiz: boş ya da sadece özel karakter")
    return safe[:80]


def batch_text(s):
    """Bir .cmd dosyasında güvenle yazılabilecek metin üretir."""
    return s.replace("%", "%%").replace('"', "'")


def http_bytes(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "set-dili"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()
    except Exception as e:
        raise SetError(f"indirilemedi ({url}): {e}")


def shortcut_dir(special):
    """Masaüstü ya da Başlat menüsü klasörünü PowerShell'den alır."""
    ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
          f"[Environment]::GetFolderPath('{special}')")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, **NO_WINDOW)
    return r.stdout.decode("utf-8", errors="replace").strip()


def type_name(v):
    if v is None:
        return "bos"
    if isinstance(v, bool):
        return "mantik"
    if isinstance(v, (int, float)):
        return "sayi"
    if isinstance(v, str):
        return "metin"
    if isinstance(v, list):
        return "liste"
    if isinstance(v, dict):
        return "sozluk"
    return "bilinmiyor"


def display(v):
    if isinstance(v, bool):
        return "dogru" if v else "yanlis"
    if v is None:
        return ""
    if isinstance(v, list):
        return "[" + ", ".join(show_item(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{show_item(k)}: {show_item(x)}" for k, x in v.items()) + "}"
    return str(v)


def show_item(v):
    if isinstance(v, str):
        return '"' + v + '"'
    return display(v)


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise SetError(f"sayı bekleniyordu, bulunan: {display(v)}")
    return v


def index_get(obj, key):
    if isinstance(obj, (list, str)):
        if isinstance(key, bool) or not isinstance(key, int):
            raise SetError("liste ve metin indeksi tam sayı olmalı")
        try:
            return obj[key]
        except IndexError:
            raise SetError(f"indeks dışında: {key}")
    if isinstance(obj, dict):
        if key not in obj:
            raise SetError(f"anahtar yok: {display(key)}")
        return obj[key]
    raise SetError(f"bu değer indekslenemez ({type_name(obj)})")


def _method(obj, name, args):
    if isinstance(obj, list):
        if name == "ekle":
            obj.append(args[0])
            return None
        if name == "cikar":
            return obj.pop(args[0] if args else -1)
        if name == "icerir":
            return args[0] in obj
        if name == "sirala":
            obj.sort()
            return None
        if name == "ters_cevir":
            obj.reverse()
            return None
    elif isinstance(obj, dict):
        if name == "al":
            if args[0] in obj:
                return obj[args[0]]
            return args[1] if len(args) > 1 else None
        if name == "ekle":
            obj[args[0]] = args[1]
            return None
        if name == "sil":
            obj.pop(args[0], None)
            return None
        if name == "anahtarlar":
            return list(obj.keys())
        if name == "degerler":
            return list(obj.values())
        if name == "icerir":
            return args[0] in obj
    elif isinstance(obj, str):
        if name == "buyuk":
            return obj.upper()
        if name == "kucuk":
            return obj.lower()
        if name == "kirp":
            return obj.strip()
        if name == "bol":
            return obj.split(args[0]) if args else obj.split()
        if name == "icerir":
            return args[0] in obj
        if name == "degistir":
            return obj.replace(args[0], args[1])
        if name == "basla":
            return obj.startswith(args[0])
        if name == "bitir":
            return obj.endswith(args[0])
    raise SetError(f"'{name}' bu değer türünde tanımlı değil ({type_name(obj)})")


def call_method(obj, name, args):
    try:
        return _method(obj, name, args)
    except SetError:
        raise
    except (IndexError, KeyError, TypeError, ValueError, AttributeError) as e:
        raise SetError(f"'{name}' metodu hatalı kullanıldı: {e}")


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
    "tip": lambda a: type_name(a[0]),
    "aralik": lambda a: list(range(int(a[0]), int(a[1]))),
    "log": lambda a: log_event(" ".join(display(x) for x in a)),
    "surum": lambda a: VERSION,
    "zaman": lambda a: round(time.time(), 2),
    "tarih": lambda a: datetime.date.today().isoformat(),
    "saat": lambda a: datetime.datetime.now().strftime("%H:%M:%S"),
}


# ================= ÇALIŞTIRICI =================

class Interpreter:
    def __init__(self, safe=False):
        self.globals = {}
        self.env = self.globals
        self.functions = {}
        self.libs = {}
        self.loaded = set()
        self.tp = {}
        self.consts = set()
        self.line = 0
        self.safe = safe
        self.gui_root = None
        self.tk = None
        self.native = {
            "http_get": self._http_get,
            "json_oku": self._json_oku,
            "json_yaz": self._json_yaz,
            "paket_kur": self._paket_kur,
            "remove_app": self._remove_app,
            "window": self._gui_window,
            "label": self._gui_label,
            "button": self._gui_button,
            "show": self._gui_show,
        }
        try:
            self.load_module("kutuphane", required=False)
        except SetError as e:
            print(f"Uyarı: {e}")

    # ---- modül yükleme (.py kütüphane ya da .set dosyası) ----
    def load_module(self, name, required=True):
        base = name
        for ext in (".py", ".set"):
            if base.endswith(ext):
                base = base[:-len(ext)]
        if base in self.loaded:
            return

        py_path = os.path.join(BASE_DIR, base + ".py")
        if os.path.isfile(py_path):
            try:
                spec = importlib.util.spec_from_file_location(f"setlib_{base}", py_path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            except Exception as e:
                raise SetError(f"kütüphane yüklenemedi ({base}): {e}")
            self.libs.update(getattr(module, "KOMUTLAR", {}))
            self.loaded.add(base)
            return

        for folder in (os.getcwd(), PACKAGE_DIR, BASE_DIR):
            set_path = os.path.join(folder, base + ".set")
            if os.path.isfile(set_path):
                self.loaded.add(base)
                with open(set_path, encoding="utf-8") as f:
                    text = f.read()
                saved = self.env
                self.env = self.globals
                try:
                    self.run_source(text)
                finally:
                    self.env = saved
                return

        if required:
            raise SetError(f"modül bulunamadı: {base} (.py ya da .set)")

    # ---- indirme / get ----
    def download(self, url):
        if self.safe:
            raise SetError("güvenli modda internetten dosya indirilemez")
        os.makedirs(CACHE_DIR, exist_ok=True)
        fname = os.path.basename(urllib.parse.urlparse(url).path) or "dosya"
        dest = os.path.join(CACHE_DIR, fname)
        data = http_bytes(url)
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

    # ---- yerel (native) fonksiyonlar ----
    def _http_get(self, a):
        return http_bytes(display(a[0])).decode("utf-8", errors="replace")

    def _json_oku(self, a):
        path = display(a[0])
        if not os.path.isfile(path):
            raise SetError(f"json dosyası bulunamadı: {path}")
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError as e:
            raise SetError(f"json hatalı: {e}")

    def _json_yaz(self, a):
        path = display(a[0])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(a[1], f, ensure_ascii=False, indent=2)

    def _paket_kur(self, a):
        name = display(a[0]).strip()
        if not re.fullmatch(r"[A-Za-z_]\w*", name):
            raise SetError("paket adı geçersiz (sadece harf, rakam ve _)")
        data = http_bytes(PACKAGE_BASE + name + ".set")
        os.makedirs(PACKAGE_DIR, exist_ok=True)
        with open(os.path.join(PACKAGE_DIR, name + ".set"), "wb") as f:
            f.write(data)
        self.loaded.discard(name)
        log_event(f"paket kuruldu: {name}")
        print(f"Paket kuruldu: {name}  (kullanmak için: import {name})")

    def _remove_app(self, a):
        label = display(a[0])
        name = clean_name(label)
        removed = False
        folder = os.path.join(APPS_DIR, name)
        if os.path.isdir(folder):
            shutil.rmtree(folder)
            removed = True
        for special in ("Desktop", "Programs"):
            d = shortcut_dir(special)
            lnk = os.path.join(d, name + ".lnk") if d else ""
            if lnk and os.path.exists(lnk):
                os.remove(lnk)
                removed = True
        if not removed:
            raise SetError(f"uygulama bulunamadı: {label}")
        log_event(f"uygulama kaldırıldı: {label}")
        print(f"Uygulama kaldırıldı: {label}")

    def _gui_window(self, a):
        import tkinter as tk
        self.tk = tk
        if self.gui_root is None:
            self.gui_root = tk.Tk()
        self.gui_root.title(display(a[0]) if a else ".set")
        if len(a) >= 3:
            self.gui_root.geometry(f"{int(a[1])}x{int(a[2])}")
        self.gui_root.configure(bg="#1e1e1e")

    def _need_window(self):
        if self.gui_root is None:
            raise SetError("önce 'window' ile pencere aç")

    def _gui_label(self, a):
        self._need_window()
        self.tk.Label(self.gui_root, text=display(a[0]), fg="#dddddd",
                      bg="#1e1e1e", font=("Segoe UI", 10)).pack(pady=4)

    def _gui_button(self, a):
        self._need_window()
        fn = display(a[1]) if len(a) > 1 else ""

        def clicked():
            if not fn:
                return
            try:
                self.call(fn, [])
            except Exception as e:
                print(f"Hata: {e}")
                log_event(f"buton hatası: {e}")

        self.tk.Button(self.gui_root, text=display(a[0]), command=clicked,
                       bg="#0e639c", fg="white", activebackground="#1177bb",
                       activeforeground="white", relief="flat",
                       padx=14, pady=6).pack(pady=6)

    def _gui_show(self, a):
        self._need_window()
        self.gui_root.mainloop()
        self.gui_root = None

    # ---- fonksiyon çağrısı ----
    def call(self, name, args):
        if self.safe and name in DANGEROUS:
            raise SetError(f"güvenli modda kapalı: {name}")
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
        if name in self.native:
            return self.native[name](args)
        if name in BUILTINS:
            return BUILTINS[name](args)
        raise SetError(f"bilinmeyen komut veya fonksiyon: {name}")

    # ---- atama ----
    def assign(self, target, value):
        if target[0] == "var":
            name = target[1]
            if name in self.consts:
                raise SetError(f"'{name}' sabit, değiştirilemez")
            self.env[name] = value
            return
        obj = self.eval(target[1])
        key = self.eval(target[2])
        if isinstance(obj, dict):
            obj[key] = value
        elif isinstance(obj, list):
            if isinstance(key, bool) or not isinstance(key, int):
                raise SetError("liste indeksi tam sayı olmalı")
            try:
                obj[key] = value
            except IndexError:
                raise SetError(f"indeks dışında: {key}")
        else:
            raise SetError(f"bu değere atama yapılamaz ({type_name(obj)})")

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
        if kind == "list":
            return [self.eval(x) for x in node[1]]
        if kind == "dict":
            result = {}
            for k, v in node[1]:
                key = self.eval(k)
                try:
                    result[key] = self.eval(v)
                except TypeError:
                    raise SetError("sözlük anahtarı liste ya da sözlük olamaz")
            return result
        if kind == "index":
            return index_get(self.eval(node[1]), self.eval(node[2]))
        if kind == "method":
            return call_method(self.eval(node[1]), node[2], [self.eval(a) for a in node[3]])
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
            if isinstance(a, list) and isinstance(b, list):
                return a + b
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

        # başlatıcı (.cmd)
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

        # kısayol
        special = "Desktop" if place == "desktop" else "Programs"
        target_dir = shortcut_dir(special)
        if not target_dir:
            raise SetError("kısayol klasörü bulunamadı")
        os.makedirs(target_dir, exist_ok=True)
        lnk = os.path.join(target_dir, safe + ".lnk")

        env = dict(os.environ, SET_LNK=lnk, SET_TARGET=cmd_path,
                   SET_WD=folder, SET_DESC=desc)
        ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:SET_LNK);"
              "$s.TargetPath=$env:SET_TARGET;"
              "$s.WorkingDirectory=$env:SET_WD;"
              "$s.Description=$env:SET_DESC;"
              "$s.Save();"
              "if(-not (Test-Path $env:SET_LNK)){exit 3}")
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                            "-Command", ps], env=env, capture_output=True, **NO_WINDOW)
        if r.returncode != 0:
            err = r.stderr.decode("mbcs", errors="replace").strip()
            raise SetError(f"kısayol oluşturulamadı (kod {r.returncode}) {err}")

        log_event(f"uygulama oluşturuldu: {name}")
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
            self.assign(node[2], self.eval(node[3]))
        elif kind == "const":
            name = node[2]
            if name in self.consts:
                raise SetError(f"'{name}' zaten sabit")
            self.globals[name] = self.eval(node[3])
            self.consts.add(name)
        elif kind == "input":
            prompt = display(self.eval(node[3])) if node[3] is not None else ""
            self.env[node[2]] = input(prompt)
        elif kind == "import":
            self.load_module(str(node[2]))
        elif kind == "call":
            self.call(node[2], [self.eval(a) for a in node[3]])
        elif kind == "exprstmt":
            self.eval(node[2])
        elif kind == "assert":
            vals = [self.eval(a) for a in node[2]]
            if not vals:
                raise SetError("assert için bir koşul gerekli")
            if not bool(vals[0]):
                msg = display(vals[1]) if len(vals) > 1 else "assert başarısız"
                raise SetError(msg)
        elif kind == "tp":
            self.tp[node[2]] = node[3]
        elif kind == "getstmt":
            print(self.fetch(node[2]))
        elif kind == "app":
            if self.safe:
                raise SetError("güvenli modda uygulama oluşturulamaz")
            self.make_app(node[2])
        elif kind == "rmapp":
            if self.safe:
                raise SetError("güvenli modda uygulama kaldırılamaz")
            self._remove_app([node[2]])
        elif kind == "if":
            for cond, body in node[2]:
                if self.eval(cond):
                    self.run_block(body)
                    return
            self.run_block(node[3])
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
        elif kind == "for":
            seq = self.eval(node[3])
            if isinstance(seq, dict):
                items = list(seq.keys())
            elif isinstance(seq, (list, str)):
                items = list(seq)
            else:
                raise SetError(f"for yalnızca liste, metin ya da sözlükte çalışır ({type_name(seq)})")
            for item in items:
                self.env[node[2]] = item
                try:
                    self.run_block(node[4])
                except _StopLoop:
                    break
        elif kind == "try":
            try:
                self.run_block(node[2])
            except (_StopLoop, _Return, _Exit):
                raise
            except Exception as e:
                if node[3]:
                    self.env[node[3]] = str(e)
                self.run_block(node[4])
        elif kind == "after":
            delay = _num(self.eval(node[2]))
            time.sleep(delay)
            self.run_block(node[3])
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
        in_comment = False
        raw_lines = text.splitlines()

        for n, raw in enumerate(raw_lines, start=1):
            s = raw.strip()

            if s == "###":
                in_comment = not in_comment
                continue
            if in_comment or not s or s.startswith("#"):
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
            m_rm = REMOVE_APP_RE.match(s)
            if m_tp:
                lines.append((n, [("tp", m_tp.group(1)), ("raw", m_tp.group(2))]))
            elif CREATE_APP_RE.match(s):
                lines.append((n, [("appstart", "create:app")]))
                in_app = True
            elif m_rm:
                lines.append((n, [("rmapp", "remove:app"), ("raw", m_rm.group(1))]))
            else:
                toks = tokenize(raw, n)
                if toks:
                    lines.append((n, toks))

        if in_comment:
            raise SetError("'###' yorum bloğu kapatılmadı", len(raw_lines))
        if in_app:
            raise SetError("'create:app' bloğu için 'end' eksik", len(raw_lines))

        program = parse_program(lines)
        self.run_block(program)


# ================= GİRİŞ =================

def report_error(message, line, src_lines):
    print(f"Hata (satır {line}): {message}")
    if src_lines and line and 0 < line <= len(src_lines):
        print(f"   > {src_lines[line - 1].rstrip()}")
    log_event(f"satır {line}: {message}")


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    safe = "--guvenli" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--guvenli"]

    if not args:
        print(f".set v{VERSION}")
        print("Kullanım: setrun dosya.set [--guvenli]")
        return 1

    path = args[0]
    if not os.path.isfile(path):
        print(f"Hata: dosya bulunamadı: {path}")
        return 1

    with open(path, encoding="utf-8") as f:
        source = f.read()
    src_lines = source.splitlines()

    interp = Interpreter(safe=safe)
    try:
        interp.run_source(source)
    except _Exit:
        pass
    except SetError as e:
        report_error(str(e), e.line or interp.line, src_lines)
        return 1
    except (_StopLoop, _Return):
        report_error("stop/return bu yerde kullanılamaz", interp.line, src_lines)
        return 1
    except Exception as e:
        report_error(f"beklenmeyen hata: {e}", interp.line, src_lines)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
