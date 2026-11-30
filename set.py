"""
.set dili çalıştırıcısı - gelişmiş sürüm
Kullanım: python set.py dosya.set
"""
import os
import re
import sys
import time
import operator
import importlib.util

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VERSION = "2.0"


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


def parse_statement(lines, idx):
    ln, toks = lines[idx]
    kind, kw = toks[0]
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

    # Fonksiyon çağrısı: isim(args) veya isim args
    if rest and rest[0] == ("op", "("):
        p = ExprParser(rest[1:], ln)
        args = p.parse_list(")")
        p.done()
    else:
        args = parse_args_tail(rest, ln)
    return ("call", ln, kw, args), idx + 1


# ================= YARDIMCILAR =================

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
        for n, raw in enumerate(text.splitlines(), start=1):
            toks = tokenize(raw, n)
            if toks:
                lines.append((n, toks))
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
