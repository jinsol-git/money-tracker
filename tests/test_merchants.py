"""가맹점 사전. 맞추는 규칙은 작은 가짜 사전으로, 실제 사전은 몇 업체와 DB 카테고리와의 짝으로 확인한다."""

from __future__ import annotations

import pytest

from app.ledger import merchants
from app.ledger.merchants import ASSET_MOVE, FUNDING, Matcher, Merchant, category_key_of, nature_of
from app.ledger.reclassify import load_lookup


def merchant(category: str, incoming: str = "refund", **options) -> Merchant:
    return Merchant(
        category=category,
        minor=options.get("minor"),
        incoming=incoming,
        incoming_category=options.get("incoming_category"),
        income_only=options.get("income_only", False),
    )


CAFE = merchant("food.cafe")
CHAIN = merchant("food.cafe", minor="커피")
SCHOOL = merchant("education.school")
GAME = merchant("entertainment.game")
FUNERAL = merchant("dues.funeral")
HOSPITAL = merchant("medical.clinic")
REFUND_ONLY = merchant("finance.tax", income_only=True)
NUMBER = merchant("apparel.platform")
MATCHER = Matcher(
    [
        (CAFE, ["가나다"]),
        (CHAIN, ["가나다라마"]),
        (SCHOOL, ["가나대학교", "가나대"]),
        (GAME, ["ABC", "XY Z"]),
        (FUNERAL, ["장례식장"]),
        (HOSPITAL, ["가나대학교병원"]),
        (REFUND_ONLY, ["세금돌려줌"]),
        (NUMBER, ["=1234"]),
    ]
)


def found(text: str, outgoing: bool = True, extra: tuple[str, ...] = ()) -> tuple[Merchant | None, str] | None:
    hit = MATCHER.find(text, outgoing, extra)
    return None if hit is None else (hit.merchant, hit.keyword)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("가나다라마 커피", (CHAIN, "가나다라마")),  # 가장 긴 말이 이긴다
        ("가나 다라마", (CHAIN, "가나다라마")),  # 띄어쓰기는 무시한다
        ("가나대 가나다", (SCHOOL, "가나대")),  # 길이가 같으면 앞의 말이 이긴다
        ("abc 결제", (GAME, "ABC")),  # 대소문자는 무시한다
        ("ABC마트", (GAME, "ABC")),  # 한글은 영문 낱말의 경계다
        ("XYZ", (GAME, "XY Z")),
        ("ABCD", None),  # 영문 말은 낱말 안에서 맞지 않는다
        ("XABC", None),
        ("1234", (NUMBER, "1234")),  # =로 적은 말은 내용 전체가 같아야 한다
        ("1234원", None),
        ("가나다 가나대학교점", (CAFE, "가나다")),  # 지점 이름 안의 더 긴 말은 버린다
        ("본사 가나대점", (SCHOOL, "가나대")),  # 다른 말이 없으면 지점 이름 안의 말이라도 쓴다
        ("가나대학교병원 장례식장", (FUNERAL, "장례식장")),  # 장례식장은 길이와 상관없이 먼저다
        ("모르는 곳", None),
    ],
)
def test_matching_rules(text, expected):
    assert found(text) == expected


def test_income_only_names_are_not_used_for_money_going_out():
    assert found("세금돌려줌", outgoing=True) is None
    assert found("세금돌려줌", outgoing=False) == (REFUND_ONLY, "세금돌려줌")


def test_extra_names_compete_by_length():
    assert found("가나 송금", extra=("가나",)) == (None, "가나")
    assert found("가나다라마", extra=("가나",)) == (CHAIN, "가나다라마")


@pytest.mark.parametrize(
    ("item", "outgoing", "nature"),
    [
        (merchant("food.cafe"), True, "expense"),
        (merchant("food.cafe"), False, "refund"),
        (merchant("shopping.used", "income", incoming_category="other_income.sale"), False, "income"),
        (merchant("living.delivery", "ask"), False, None),  # 이름만으로 모르면 검토에 남긴다
        (merchant("living.delivery", "ask"), True, "expense"),
        (merchant(ASSET_MOVE, "asset_move"), True, "asset_move"),
        (merchant(ASSET_MOVE, "asset_move"), False, "asset_move"),
        (merchant(FUNDING, "internal"), True, "funding"),  # 상품권은 쓸 때 지출로 잡힌다
        (merchant(FUNDING, "internal"), False, "internal"),
    ],
)
def test_nature_follows_the_direction(item, outgoing, nature):
    assert nature_of(item, outgoing) == nature


def test_category_follows_the_nature():
    insurer = merchant("insurance.life", incoming_category="medical")
    assert category_key_of(insurer, "expense") == "insurance.life"
    assert category_key_of(insurer, "refund") == "medical"  # 보험금은 병원비를 돌려받는 돈이다
    assert category_key_of(insurer, "refund", card_refund=True) == "insurance.life"  # 카드 결제 취소는 쓴 곳으로
    assert category_key_of(merchant("food.cafe", minor="커피"), "expense") == "food.cafe:커피"
    assert category_key_of(merchant(ASSET_MOVE, "asset_move"), "expense") is None


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("이디야커피 가나점", "food.cafe:커피"),
        ("파리바게뜨", "food.cafe:베이커리"),
        ("다이소 가나점", "living.goods"),
        ("GS25 가나점", "living.convenience"),
        ("가나동물병원", "pet.hospital"),
        ("가나필라테스", "sports.pilates"),
        ("초록우산 어린이재단", "donation.charity"),
        ("하이마트", "shopping.electronics"),
        ("맥도날드 서울대입구역점", "food.dining:버거·패스트푸드"),  # 지점 이름의 '서울대'는 세지 않는다
    ],
)
def test_real_dictionary_knows_common_places(text, key):
    hit = merchants.find(text, outgoing=True)
    assert hit is not None and hit.merchant is not None
    assert hit.merchant.category_key == key


def test_real_dictionary_keeps_english_names_inside_words_apart():
    hit = merchants.find("DESKTOP", outgoing=True)
    assert hit is None or hit.keyword != "SKT"


def test_every_dictionary_category_is_in_the_database(session):
    lookup = load_lookup(session)
    missing, wrong_kind = [], []
    for item, keywords in merchants.entries():
        assert keywords
        if item.category.startswith("@"):
            assert item.category in (ASSET_MOVE, FUNDING)
            continue
        out_kind = "income" if item.income_only and item.incoming == "income" else "expense"
        checks = [(item.category, out_kind), (item.category_key, out_kind)]
        if item.incoming_category:
            checks.append((item.incoming_category, "income" if item.incoming == "income" else "expense"))
        for key, kind in checks:
            category = lookup.keys.get(key)
            if category is None:
                missing.append(key)
            elif lookup.kinds[category] != kind:
                wrong_kind.append((key, kind))
    assert missing == [] and wrong_kind == []
