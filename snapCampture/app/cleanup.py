"""基础的转写文本清理：去除明显语气词、修正多余空格。

规则保持保守，尽量不破坏正常语义：
* 只删除句首/标点后的语气词；
* 行内只删除几乎没有实义的“嗯 / 呃”；
* “啊 / 呀 / 额”等可能承载语义的字词不做行内删除。
云端已同时开启 ``disfluency``（顺滑）参数，本地清理作为可选补充。
"""

from __future__ import annotations

import re

_CJK_RANGES = r"㐀-䶿一-鿿豈-﫿"

# 句首（或句号/换行之后）的连续语气词
_LEADING_FILLER = re.compile(
    r"(^|[。！？!?；;\n])[ \t]*"
    r"(?:(?:嗯+|呃+|额+|唔+|唉+|诶+|啊+|呀+|um+|uh+|erm+|hmm+)[ \t]*"
    r"(?:[，,、。．.!！?？;；:：]+[ \t]*|[ \t]+|$))+",
    re.IGNORECASE,
)

# 行内的“嗯 / 呃”基本都是语气词；不处理“额”（可能组成“额头”等词）
_INLINE_FILLER = re.compile(r"(?:嗯+|呃+)[，,]?")

# 独立的英文语气词
_EN_FILLER = re.compile(r"\b(?:um+|uh+|erm+|hmm+|er)\b[,\s]*", re.IGNORECASE)

_SPACES_BETWEEN_CJK = re.compile(
    rf"(?<=[{_CJK_RANGES}])[ \t]+(?=[{_CJK_RANGES}])"
)
_SPACES_BEFORE_CJK_PUNCT = re.compile(
    r"[ \t]+(?=[，。！？；：、）】》”’])"
)
_SPACES_AFTER_OPENING = re.compile(r"(?<=[（【《“‘])[ \t]+")
_SPACES_AFTER_CJK_PUNCT = re.compile(r"(?<=[，。！？；：、])[ \t]+")
_MULTI_SPACES = re.compile(r"[ \t]{2,}")
_SPACES_AROUND_NEWLINE = re.compile(r" *\n *")


def cleanup_text(text: str) -> str:
    """清理转写文本；空输入返回空字符串。"""
    if not text:
        return ""

    result = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    result = _LEADING_FILLER.sub(r"\1", result)
    result = _INLINE_FILLER.sub("", result)
    result = _EN_FILLER.sub("", result)

    result = _SPACES_BETWEEN_CJK.sub("", result)
    result = _SPACES_BEFORE_CJK_PUNCT.sub("", result)
    result = _SPACES_AFTER_OPENING.sub("", result)
    result = _SPACES_AFTER_CJK_PUNCT.sub("", result)
    result = _MULTI_SPACES.sub(" ", result)
    result = _SPACES_AROUND_NEWLINE.sub("\n", result)
    return result.strip()
