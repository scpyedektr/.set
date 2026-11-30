"""
.set kütüphanesi - kutuphane.py
Her fonksiyon bir liste (args) alır ve sonuç döndürür.
Yeni fonksiyon eklemek için fonksiyonu yazıp KOMUTLAR'a ekle.
"""
import random
import datetime


def toplam(args):
    return sum(args)


def carp(args):
    result = 1
    for a in args:
        result *= a
    return result


def en_buyuk(args):
    return max(args)


def en_kucuk(args):
    return min(args)


def kare(args):
    return args[0] * args[0]


def kok(args):
    return args[0] ** 0.5


def ters(args):
    return str(args[0])[::-1]


def buyuk_harf(args):
    return str(args[0]).upper()


def kucuk_harf(args):
    return str(args[0]).lower()


def rastgele(args):
    return random.randint(int(args[0]), int(args[1]))


def tarih(args):
    return datetime.date.today().isoformat()


def saat(args):
    return datetime.datetime.now().strftime("%H:%M:%S")


def birlestir(args):
    return "".join(str(a) for a in args)


KOMUTLAR = {
    "toplam": toplam,
    "carp": carp,
    "en_buyuk": en_buyuk,
    "en_kucuk": en_kucuk,
    "kare": kare,
    "kok": kok,
    "ters": ters,
    "buyuk_harf": buyuk_harf,
    "kucuk_harf": kucuk_harf,
    "rastgele": rastgele,
    "tarih": tarih,
    "saat": saat,
    "birlestir": birlestir,
}
