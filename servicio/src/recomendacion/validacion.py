"""Ayudas de validación y texto compartidas (equivalentes a `@adogtame/shared`)."""

import re
import unicodedata

# Los espacios que `String.prototype.trim` de JavaScript recorta (distintos de `str.strip` de Python).
_ESPACIOS_JS = (
    "".join(
        chr(c)
        for c in (
            0x09,
            0x0A,
            0x0B,
            0x0C,
            0x0D,
            0x20,
            0xA0,
            0x1680,
            *range(0x2000, 0x200B),
            0x2028,
            0x2029,
            0x202F,
            0x205F,
        )
    )
    + chr(0x3000)
    + chr(0xFEFF)
)
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ETIQUETAS = re.compile(r"<[^>]*>")


def trim_js(texto: str) -> str:
    return texto.strip(_ESPACIOS_JS)


def largo_js(texto: str) -> int:
    """Largo en unidades UTF-16, como `string.length` en JavaScript."""
    return len(texto.encode("utf-16-le", "surrogatepass")) // 2


def cortar_js(texto: str, maximo: int) -> str:
    """`texto.slice(0, maximo)` con unidades UTF-16 (un par sustituto partido se descarta)."""
    return texto.encode("utf-16-le", "surrogatepass")[: maximo * 2].decode("utf-16-le", "ignore")


def sanitizar_texto(valor: str) -> str:
    """
    Sanitiza un texto libre (RNF-21): normaliza Unicode, elimina caracteres de control (salvo salto de
    línea y tabulación), etiquetas HTML y recorta espacios.
    """
    return trim_js(_ETIQUETAS.sub("", _CONTROL.sub("", unicodedata.normalize("NFC", valor))))
