"""가맹점 이름 사전. 뱅크샐러드가 분류하지 못한 거래를 업체 이름으로 나눈다.

사전은 merchants.json에 한 줄에 한 업체씩 있다.
- c: 카테고리 키(중분류). 돈 이동이면 '@asset_move', 상품권처럼 쓸 때 지출로 잡히는 충전이면 '@funding'이다.
- n: 소분류 이름. 없을 수 있다.
- i: 들어온 돈의 성격. refund(환불), income(수입), ask(검토에 남김), internal(내 돈 이동), asset_move.
- ic: 들어온 돈의 카테고리 키. 없으면 c를 쓴다. 보험금은 의료·건강, 당첨금은 기타수입이다.
- o: 들어온 돈에만 쓰는 항목이다(근로장려금, 세금 환급 등).
- k: 거래 내용에서 찾는 말.

맞추는 규칙
- 가장 길게 맞는 말이 이긴다. 길이가 같으면 앞에 나온 말이 이긴다. '장례식장'은 길이와 상관없이 먼저다.
- 띄어쓰기와 대소문자는 무시한다. 영문·숫자로만 된 말은 앞뒤가 영문·숫자가 아닐 때만 맞는다(DESKTOP에 SKT가 걸리지 않게).
- '=1234'처럼 =로 시작하는 말은 숫자 이름이라 내용 전체가 같을 때만 맞는다.
- '○○ 강남점'처럼 '점'으로 끝나면 지점 이름 안에서 맞은 말은 다른 말이 맞았을 때 버린다.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path

DATA = Path(__file__).with_name("merchants.json")
ASSET_MOVE = "@asset_move"
FUNDING = "@funding"
PRIORITY = frozenset({"장례식장"})
CACHE_SIZE = 8192


@dataclass(frozen=True)
class Merchant:
    category: str
    minor: str | None
    incoming: str
    incoming_category: str | None
    income_only: bool

    @property
    def category_key(self) -> str:
        """소분류까지 붙인 카테고리 키. DB의 소분류 키가 '중분류:소분류' 꼴이다."""
        return f"{self.category}:{self.minor}" if self.minor else self.category


@dataclass(frozen=True)
class Hit:
    merchant: Merchant | None  # 사전 밖에서 함께 견준 말(페이 이름)이면 None
    keyword: str
    length: int
    start: int  # 원문에서의 위치
    end: int


def _fold(text: str) -> tuple[str, tuple[int, ...]]:
    """띄어쓰기를 지우고 대소문자를 없앤 글과, 그 글자마다 원문의 위치."""
    chars: list[str] = []
    positions: list[int] = []
    for position, char in enumerate(text):
        if char.isspace():
            continue
        folded = char.casefold()
        chars.append(folded if len(folded) == 1 else char)
        positions.append(position)
    return "".join(chars), tuple(positions)


def _is_word_char(text: str, position: int) -> bool:
    return 0 <= position < len(text) and text[position].isascii() and text[position].isalnum()


class Matcher:
    def __init__(self, merchants: Sequence[tuple[Merchant, Sequence[str]]]):
        self._exact: dict[str, tuple[Merchant, str]] = {}
        self._index: dict[str, list[tuple[str, Merchant, str, bool]]] = defaultdict(list)
        for merchant, keywords in merchants:
            for keyword in keywords:
                if keyword.startswith("="):
                    self._exact.setdefault(_fold(keyword[1:])[0], (merchant, keyword[1:]))
                    continue
                key = _fold(keyword)[0]
                if len(key) >= 2:  # 한 글자는 다른 이름 안에 너무 쉽게 들어 있어 쓰지 않는다
                    self._index[key[:2]].append((key, merchant, keyword, keyword.isascii()))
        self._hits = lru_cache(maxsize=CACHE_SIZE)(self._find_hits)

    def _find_hits(self, text: str) -> tuple[Hit, ...]:
        flat, positions = _fold(text)
        if not flat:
            return ()
        exact = self._exact.get(flat)
        if exact is not None:
            merchant, keyword = exact
            return (Hit(merchant, keyword, len(flat), positions[0], positions[-1] + 1),)
        found: list[Hit] = []
        for start in range(len(flat)):
            for key, merchant, keyword, ascii_only in self._index.get(flat[start : start + 2], ()):
                if not flat.startswith(key, start):
                    continue
                first, last = positions[start], positions[start + len(key) - 1]
                if ascii_only and (_is_word_char(text, first - 1) or _is_word_char(text, last + 1)):
                    continue
                found.append(Hit(merchant, keyword, len(key), first, last + 1))
        return tuple(found)

    def find(self, text: str, outgoing: bool, extra: Sequence[str] = ()) -> Hit | None:
        """거래 내용에서 가장 잘 맞는 업체. 들어온 돈에만 쓰는 항목은 나간 돈에 쓰지 않는다.

        extra는 사전 밖에서 같은 규칙으로 견줄 말이다(통장과 연결된 페이 이름).
        """
        hits = [hit for hit in self._hits(text) if not (outgoing and hit.merchant and hit.merchant.income_only)]
        if extra:
            flat, positions = _fold(text)
            for word in extra:
                key = _fold(word)[0]
                start = flat.find(key) if key else -1
                if start >= 0:
                    hits.append(Hit(None, word, len(key), positions[start], positions[start + len(key) - 1] + 1))
        if not hits:
            return None
        hits = _without_branch_names(hits, text)
        for hit in hits:
            if hit.keyword in PRIORITY:
                return hit
        return min(hits, key=lambda hit: (-hit.length, hit.start))


def _without_branch_names(hits: list[Hit], text: str) -> list[Hit]:
    """'맥도날드 서울대입구역점'의 '서울대'처럼 지점 이름 안에서 맞은 말을 뺀다. 다른 말이 남을 때만 뺀다."""
    stripped = text.rstrip()
    if len(hits) < 2 or not stripped.endswith("점"):
        return hits
    last_space = stripped.rfind(" ")
    rest = [
        hit
        for hit in hits
        if hit.end != len(stripped) - 1 and not (last_space >= 0 and hit.start > last_space)
    ]
    return rest or hits


def _merchant(item: dict) -> Merchant:
    return Merchant(
        category=item["c"],
        minor=item.get("n"),
        incoming=item["i"],
        incoming_category=item.get("ic"),
        income_only=bool(item.get("o")),
    )


@cache
def entries() -> tuple[tuple[Merchant, tuple[str, ...]], ...]:
    items = json.loads(DATA.read_text(encoding="utf-8"))
    return tuple((_merchant(item), tuple(item["k"])) for item in items)


@cache
def matcher() -> Matcher:
    return Matcher(entries())


def find(text: str, outgoing: bool, extra: Sequence[str] = ()) -> Hit | None:
    return matcher().find(text, outgoing, tuple(extra))


def nature_of(merchant: Merchant, outgoing: bool) -> str | None:
    """이 업체와 오간 돈의 성격. 이름만으로 정할 수 없으면 None이라 검토에 남는다."""
    if merchant.category == ASSET_MOVE:
        return "asset_move"
    if outgoing:
        return "funding" if merchant.category == FUNDING else "expense"
    if merchant.incoming == "ask":
        return None
    return merchant.incoming


def category_key_of(merchant: Merchant, nature: str, card_refund: bool = False) -> str | None:
    """성격에 맞는 카테고리 키. 카드 결제 취소는 쓴 곳의 카테고리로 되돌린다."""
    if merchant.category.startswith("@"):
        return None
    if nature == "expense" or (nature == "refund" and card_refund):
        return merchant.category_key
    if nature in ("refund", "income"):
        return merchant.incoming_category or merchant.category_key
    return None
