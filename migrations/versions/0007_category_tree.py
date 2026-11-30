"""category tree

대분류 아래에 중분류와 소분류를 두고, 운동과 기부 대분류를 새로 만든다. 가맹점 사전이 이 카테고리로 거래를 나눈다.
보고서 뷰는 지금처럼 대분류로 묶어 내보내고 중분류와 소분류는 뒤 열에 더한다. 카페/간식과 휴대폰·인터넷은
같은 대분류의 중분류로 옮기므로 합계는 그대로다.

이 마이그레이션을 먼저 실행해도 지금 배포된 앱은 동작하지만, 그 앱의 카테고리 목록에는 중분류와 소분류까지
보인다. 실행한 뒤 바로 병합해 대분류만 고르는 앱을 배포한다.

Revision ID: 0007
Revises: 0006
"""

from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None

# 키, 이름, 정렬 순서, 되돌릴 때 옮길 대분류
MAJORS = [("sports", "운동", 65, "entertainment"), ("donation", "기부", 125, "dues")]
MIDDLES = [  # 키, 이름, 대분류 키, 대분류 안의 정렬 순서
    ("food.dining", "외식", "food", 10),
    ("food.delivery", "배달·포장", "food", 20),
    ("food.cafe", "카페·디저트", "food", 30),
    ("food.grocery", "장보기", "food", 40),
    ("food.bar", "술·주점", "food", 50),
    ("food.cafeteria", "구내식당·도시락", "food", 60),
    ("housing.rent", "월세·관리비", "housing", 10),
    ("housing.moving", "이사·중개", "housing", 20),
    ("housing.repair", "수리·인테리어", "housing", 30),
    ("housing.public", "공공임대·보증", "housing", 40),
    ("finance.utility", "공과금", "finance", 10),
    ("finance.tax", "세금", "finance", 20),
    ("finance.penalty", "과태료·범칙금", "finance", 30),
    ("finance.social", "사회보험", "finance", 40),
    ("finance.fee", "공공 수수료", "finance", 50),
    ("telecom.mobile", "휴대폰", "telecom", 10),
    ("telecom.internet", "인터넷·TV", "telecom", 20),
    ("living.convenience", "편의점", "living", 10),
    ("living.mart", "마트·창고형", "living", 20),
    ("living.goods", "생필품·다이소", "living", 30),
    ("living.baby", "육아·유아", "living", 40),
    ("living.laundry", "세탁·청소", "living", 50),
    ("living.rental", "렌탈", "living", 60),
    ("living.delivery", "택배·우편", "living", 70),
    ("living.service", "생활 서비스", "living", 80),
    ("shopping.online", "온라인 종합몰", "shopping", 10),
    ("shopping.overseas", "해외직구", "shopping", 20),
    ("shopping.department", "백화점·아울렛·면세점", "shopping", 30),
    ("shopping.electronics", "전자제품", "shopping", 40),
    ("shopping.furniture", "가구·리빙", "shopping", 50),
    ("shopping.hobby", "취미·문구", "shopping", 60),
    ("shopping.used", "중고·리셀", "shopping", 70),
    ("apparel.platform", "패션 플랫폼", "apparel", 10),
    ("apparel.brand", "의류 브랜드", "apparel", 20),
    ("apparel.shoes", "신발·잡화", "apparel", 30),
    ("beauty.cosmetics", "화장품", "beauty", 10),
    ("beauty.hair", "미용실", "beauty", 20),
    ("beauty.care", "네일·피부관리", "beauty", 30),
    ("medical.clinic", "병원", "medical", 10),
    ("medical.pharmacy", "약국", "medical", 20),
    ("medical.checkup", "검진·검사", "medical", 30),
    ("medical.eyewear", "안경·렌즈", "medical", 40),
    ("medical.care", "산후·요양·상담", "medical", 50),
    ("medical.supplement", "건강식품", "medical", 60),
    ("sports.gym", "헬스·PT", "sports", 10),
    ("sports.pilates", "필라테스·요가", "sports", 20),
    ("sports.golf", "골프", "sports", 30),
    ("sports.ski", "스키·보드", "sports", 40),
    ("sports.leisure", "레저 스포츠", "sports", 50),
    ("sports.app", "운동 앱·매칭", "sports", 60),
    ("education.academy", "학원·교습", "education", 10),
    ("education.online", "온라인 강의", "education", 20),
    ("education.language", "어학·시험", "education", 30),
    ("education.kids", "학습지·유아교육", "education", 40),
    ("education.school", "학교·등록금", "education", 50),
    ("education.study", "독서실·스터디카페", "education", 60),
    ("entertainment.movie", "영화", "entertainment", 10),
    ("entertainment.show", "공연·전시·경기", "entertainment", 20),
    ("entertainment.park", "테마파크·관광지", "entertainment", 30),
    ("entertainment.game", "게임", "entertainment", 40),
    ("entertainment.play", "놀이", "entertainment", 50),
    ("entertainment.streaming", "방송 후원", "entertainment", 60),
    ("entertainment.lottery", "복권·토토", "entertainment", 70),
    ("travel.stay", "숙박", "travel", 10),
    ("travel.flight", "항공", "travel", 20),
    ("travel.package", "여행 상품·투어", "travel", 30),
    ("travel.ferry", "여객선", "travel", 40),
    ("travel.abroad", "해외 현지 결제", "travel", 50),
    ("transport.public", "대중교통", "transport", 10),
    ("transport.rail", "철도·고속버스", "transport", 20),
    ("transport.taxi", "택시·모빌리티", "transport", 30),
    ("transport.micro", "자전거·킥보드", "transport", 40),
    ("car.fuel", "주유·충전", "car", 10),
    ("car.parking", "주차", "car", 20),
    ("car.toll", "통행료", "car", 30),
    ("car.maintenance", "정비·세차", "car", 40),
    ("car.rental", "렌터카·카셰어링", "car", 50),
    ("car.etc", "운전 관련", "car", 60),
    ("subscription.video", "영상", "subscription", 10),
    ("subscription.music", "음악", "subscription", 20),
    ("subscription.reading", "웹툰·전자책 구독", "subscription", 30),
    ("subscription.work", "업무·AI 도구", "subscription", 40),
    ("subscription.cloud", "클라우드·저장공간", "subscription", 50),
    ("subscription.membership", "멤버십", "subscription", 60),
    ("subscription.app", "앱스토어·게임 구독", "subscription", 70),
    ("subscription.security", "VPN·보안", "subscription", 80),
    ("subscription.learning", "학습 앱", "subscription", 90),
    ("books.store", "서점", "books", 10),
    ("books.ebook", "전자책·웹툰 단건", "books", 20),
    ("insurance.nonlife", "손해보험", "insurance", 10),
    ("insurance.life", "생명보험", "insurance", 20),
    ("insurance.etc", "보증·공제", "insurance", 30),
    ("dues.event", "축의·부의", "dues", 10),
    ("dues.gift", "선물", "dues", 20),
    ("dues.club", "모임·회비", "dues", 30),
    ("dues.flower", "꽃·화환", "dues", 40),
    ("dues.funeral", "장례·상조", "dues", 50),
    ("donation.charity", "후원 단체", "donation", 10),
    ("donation.religion", "종교 헌금", "donation", 20),
    ("donation.politics", "정치후원금", "donation", 30),
    ("pet.hospital", "동물병원", "pet", 10),
    ("pet.goods", "사료·용품", "pet", 20),
    ("pet.care", "미용·호텔·유치원", "pet", 30),
    ("salary.wage", "월급", "salary", 10),
    ("salary.bonus", "상여", "salary", 20),
    ("salary.parttime", "아르바이트", "salary", 30),
    ("financial_income.interest", "이자", "financial_income", 10),
    ("financial_income.dividend", "배당", "financial_income", 20),
    ("financial_income.verify", "계좌 인증(1원)", "financial_income", 30),
    ("other_income.sale", "판매 대금", "other_income", 10),
    ("other_income.gig", "부업·플랫폼 정산", "other_income", 20),
    ("other_income.support", "환급·지원금", "other_income", 30),
    ("other_income.prize", "당첨·리워드", "other_income", 40),
]
MINORS = [  # 키, 이름, 중분류 키, 중분류 안의 정렬 순서
    ("food.dining:한식", "한식", "food.dining", 10),
    ("food.dining:고기·구이", "고기·구이", "food.dining", 20),
    ("food.dining:국밥·탕", "국밥·탕", "food.dining", 30),
    ("food.dining:분식", "분식", "food.dining", 40),
    ("food.dining:치킨", "치킨", "food.dining", 50),
    ("food.dining:피자", "피자", "food.dining", 60),
    ("food.dining:버거·패스트푸드", "버거·패스트푸드", "food.dining", 70),
    ("food.dining:중식", "중식", "food.dining", 80),
    ("food.dining:일식", "일식", "food.dining", 90),
    ("food.dining:양식", "양식", "food.dining", 100),
    ("food.dining:아시아", "아시아", "food.dining", 110),
    ("food.dining:뷔페·패밀리레스토랑", "뷔페·패밀리레스토랑", "food.dining", 120),
    ("food.dining:족발·보쌈", "족발·보쌈", "food.dining", 130),
    ("food.dining:샌드위치·토스트", "샌드위치·토스트", "food.dining", 140),
    ("food.delivery:배달 앱", "배달 앱", "food.delivery", 10),
    ("food.delivery:포장", "포장", "food.delivery", 20),
    ("food.cafe:커피", "커피", "food.cafe", 10),
    ("food.cafe:음료·차", "음료·차", "food.cafe", 20),
    ("food.cafe:베이커리", "베이커리", "food.cafe", 30),
    ("food.cafe:디저트·떡", "디저트·떡", "food.cafe", 40),
    ("food.cafe:아이스크림·빙수", "아이스크림·빙수", "food.cafe", 50),
    ("food.cafe:도넛", "도넛", "food.cafe", 60),
    ("food.grocery:온라인 장보기", "온라인 장보기", "food.grocery", 10),
    ("food.grocery:반찬·밀키트", "반찬·밀키트", "food.grocery", 20),
    ("food.grocery:정육·수산", "정육·수산", "food.grocery", 30),
    ("food.grocery:과일·채소", "과일·채소", "food.grocery", 40),
    ("food.grocery:무인 할인점", "무인 할인점", "food.grocery", 50),
    ("food.grocery:친환경·생협", "친환경·생협", "food.grocery", 60),
    ("food.bar:호프·포차", "호프·포차", "food.bar", 10),
    ("food.bar:이자카야", "이자카야", "food.bar", 20),
    ("food.bar:와인·바", "와인·바", "food.bar", 30),
    ("food.bar:요리주점", "요리주점", "food.bar", 40),
    ("food.cafeteria:단체급식", "단체급식", "food.cafeteria", 10),
    ("food.cafeteria:도시락", "도시락", "food.cafeteria", 20),
    ("housing.rent:월세", "월세", "housing.rent", 10),
    ("housing.rent:관리비", "관리비", "housing.rent", 20),
    ("finance.utility:전기", "전기", "finance.utility", 10),
    ("finance.utility:가스", "가스", "finance.utility", 20),
    ("finance.utility:수도", "수도", "finance.utility", 30),
    ("finance.utility:난방", "난방", "finance.utility", 40),
    ("finance.tax:국세", "국세", "finance.tax", 10),
    ("finance.tax:지방세", "지방세", "finance.tax", 20),
    ("finance.tax:관세", "관세", "finance.tax", 30),
    ("finance.social:국민연금", "국민연금", "finance.social", 10),
    ("finance.social:건강보험", "건강보험", "finance.social", 20),
    ("finance.social:고용·산재", "고용·산재", "finance.social", 30),
    ("finance.fee:민원·증명", "민원·증명", "finance.fee", 10),
    ("finance.fee:여권", "여권", "finance.fee", 20),
    ("finance.fee:등기·법원", "등기·법원", "finance.fee", 30),
    ("finance.fee:공공시설", "공공시설", "finance.fee", 40),
    ("telecom.mobile:이동통신", "이동통신", "telecom.mobile", 10),
    ("telecom.mobile:알뜰폰", "알뜰폰", "telecom.mobile", 20),
    ("telecom.mobile:로밍·eSIM", "로밍·eSIM", "telecom.mobile", 30),
    ("living.mart:SSM", "SSM", "living.mart", 10),
    ("living.mart:대형마트", "대형마트", "living.mart", 20),
    ("living.baby:유아용품", "유아용품", "living.baby", 10),
    ("living.baby:기저귀·분유", "기저귀·분유", "living.baby", 20),
    ("living.baby:유아동 의류몰", "유아동 의류몰", "living.baby", 30),
    ("living.baby:이유식", "이유식", "living.baby", 40),
    ("living.laundry:세탁", "세탁", "living.laundry", 10),
    ("living.laundry:청소", "청소", "living.laundry", 20),
    ("living.delivery:국제 특송", "국제 특송", "living.delivery", 10),
    ("living.delivery:편의점 택배", "편의점 택배", "living.delivery", 20),
    ("living.delivery:퀵·용달", "퀵·용달", "living.delivery", 30),
    ("living.service:수선", "수선", "living.service", 10),
    ("living.service:열쇠", "열쇠", "living.service", 20),
    ("living.service:사진·인쇄", "사진·인쇄", "living.service", 30),
    ("living.service:돌봄·가사", "돌봄·가사", "living.service", 40),
    ("living.service:서비스 중개", "서비스 중개", "living.service", 50),
    ("living.service:방역", "방역", "living.service", 60),
    ("shopping.online:오픈마켓", "오픈마켓", "shopping.online", 10),
    ("shopping.online:홈쇼핑", "홈쇼핑", "shopping.online", 20),
    ("shopping.online:크라우드펀딩", "크라우드펀딩", "shopping.online", 30),
    ("shopping.overseas:배송·구매대행", "배송·구매대행", "shopping.overseas", 10),
    ("shopping.department:백화점", "백화점", "shopping.department", 10),
    ("shopping.department:쇼핑몰", "쇼핑몰", "shopping.department", 20),
    ("shopping.electronics:생활 가전", "생활 가전", "shopping.electronics", 10),
    ("shopping.electronics:주방 가전", "주방 가전", "shopping.electronics", 20),
    ("shopping.electronics:음향", "음향", "shopping.electronics", 30),
    ("shopping.electronics:카메라", "카메라", "shopping.electronics", 40),
    ("shopping.electronics:PC·주변기기", "PC·주변기기", "shopping.electronics", 50),
    ("shopping.electronics:휴대폰 매장", "휴대폰 매장", "shopping.electronics", 60),
    ("shopping.furniture:침대·매트리스", "침대·매트리스", "shopping.furniture", 10),
    ("shopping.furniture:침구", "침구", "shopping.furniture", 20),
    ("shopping.furniture:주방·식기", "주방·식기", "shopping.furniture", 30),
    ("shopping.hobby:문구", "문구", "shopping.hobby", 10),
    ("shopping.hobby:꽃", "꽃", "shopping.hobby", 20),
    ("shopping.hobby:공예·DIY", "공예·DIY", "shopping.hobby", 30),
    ("shopping.hobby:악기", "악기", "shopping.hobby", 40),
    ("shopping.hobby:캐릭터·굿즈", "캐릭터·굿즈", "shopping.hobby", 50),
    ("shopping.hobby:장난감·프라모델", "장난감·프라모델", "shopping.hobby", 60),
    ("shopping.hobby:음반", "음반", "shopping.hobby", 70),
    ("apparel.brand:SPA·캐주얼", "SPA·캐주얼", "apparel.brand", 10),
    ("apparel.brand:스포츠·아웃도어", "스포츠·아웃도어", "apparel.brand", 20),
    ("apparel.brand:명품", "명품", "apparel.brand", 30),
    ("apparel.brand:언더웨어", "언더웨어", "apparel.brand", 40),
    ("apparel.brand:여성·남성복", "여성·남성복", "apparel.brand", 50),
    ("apparel.shoes:신발", "신발", "apparel.shoes", 10),
    ("apparel.shoes:가방", "가방", "apparel.shoes", 20),
    ("apparel.shoes:안경테·선글라스", "안경테·선글라스", "apparel.shoes", 30),
    ("apparel.shoes:액세서리", "액세서리", "apparel.shoes", 40),
    ("beauty.care:네일", "네일", "beauty.care", 10),
    ("beauty.care:속눈썹", "속눈썹", "beauty.care", 20),
    ("beauty.care:왁싱", "왁싱", "beauty.care", 30),
    ("beauty.care:에스테틱", "에스테틱", "beauty.care", 40),
    ("medical.clinic:종합·대학병원", "종합·대학병원", "medical.clinic", 10),
    ("medical.clinic:의원", "의원", "medical.clinic", 20),
    ("medical.clinic:치과", "치과", "medical.clinic", 30),
    ("medical.clinic:한의원", "한의원", "medical.clinic", 40),
    ("medical.clinic:피부과·성형", "피부과·성형", "medical.clinic", 50),
    ("medical.clinic:정신건강", "정신건강", "medical.clinic", 60),
    ("medical.clinic:전문병원", "전문병원", "medical.clinic", 70),
    ("medical.eyewear:보청기", "보청기", "medical.eyewear", 10),
    ("medical.care:요양", "요양", "medical.care", 10),
    ("medical.care:산후", "산후", "medical.care", 20),
    ("medical.care:상담", "상담", "medical.care", 30),
    ("sports.golf:스크린골프", "스크린골프", "sports.golf", 10),
    ("sports.golf:골프장", "골프장", "sports.golf", 20),
    ("sports.golf:연습장", "연습장", "sports.golf", 30),
    ("sports.leisure:클라이밍", "클라이밍", "sports.leisure", 10),
    ("sports.leisure:수영", "수영", "sports.leisure", 20),
    ("sports.leisure:테니스", "테니스", "sports.leisure", 30),
    ("sports.leisure:볼링", "볼링", "sports.leisure", 40),
    ("sports.leisure:풋살·축구", "풋살·축구", "sports.leisure", 50),
    ("sports.leisure:등산·캠핑", "등산·캠핑", "sports.leisure", 60),
    ("sports.leisure:낚시", "낚시", "sports.leisure", 70),
    ("sports.leisure:격투기", "격투기", "sports.leisure", 80),
    ("sports.leisure:댄스", "댄스", "sports.leisure", 90),
    ("sports.leisure:서핑·수상레저", "서핑·수상레저", "sports.leisure", 100),
    ("education.academy:영어·어학", "영어·어학", "education.academy", 10),
    ("education.academy:공부방·교습", "공부방·교습", "education.academy", 20),
    ("education.academy:수학·과학", "수학·과학", "education.academy", 30),
    ("education.academy:입시·관리형", "입시·관리형", "education.academy", 40),
    ("education.academy:독서·논술", "독서·논술", "education.academy", 50),
    ("education.academy:예체능", "예체능", "education.academy", 60),
    ("education.academy:코딩·로봇", "코딩·로봇", "education.academy", 70),
    ("education.academy:성인·자격", "성인·자격", "education.academy", 80),
    ("education.language:응시료", "응시료", "education.language", 10),
    ("education.school:어린이집·유치원", "어린이집·유치원", "education.school", 10),
    ("education.school:초중고", "초중고", "education.school", 20),
    ("education.school:대학", "대학", "education.school", 30),
    ("entertainment.play:노래방", "노래방", "entertainment.play", 10),
    ("entertainment.play:PC방", "PC방", "entertainment.play", 20),
    ("entertainment.play:보드게임·방탈출", "보드게임·방탈출", "entertainment.play", 30),
    ("entertainment.play:만화카페", "만화카페", "entertainment.play", 40),
    ("entertainment.play:사진관", "사진관", "entertainment.play", 50),
    ("entertainment.play:키즈카페", "키즈카페", "entertainment.play", 60),
    ("entertainment.play:찜질방·사우나", "찜질방·사우나", "entertainment.play", 70),
    ("travel.stay:호텔", "호텔", "travel.stay", 10),
    ("travel.stay:리조트·콘도", "리조트·콘도", "travel.stay", 20),
    ("travel.stay:펜션·민박", "펜션·민박", "travel.stay", 30),
    ("travel.stay:캠핑장", "캠핑장", "travel.stay", 40),
    ("travel.stay:예약 앱", "예약 앱", "travel.stay", 50),
    ("travel.stay:한달살기·단기임대", "한달살기·단기임대", "travel.stay", 60),
    ("travel.flight:공항 라운지", "공항 라운지", "travel.flight", 10),
    ("travel.package:유람선·크루즈", "유람선·크루즈", "travel.package", 10),
    ("travel.abroad:일본", "일본", "travel.abroad", 10),
    ("travel.abroad:동남아", "동남아", "travel.abroad", 20),
    ("travel.abroad:미주", "미주", "travel.abroad", 30),
    ("travel.abroad:유럽", "유럽", "travel.abroad", 40),
    ("travel.abroad:중화권", "중화권", "travel.abroad", 50),
    ("travel.abroad:대양주", "대양주", "travel.abroad", 60),
    ("transport.public:지하철·버스", "지하철·버스", "transport.public", 10),
    ("transport.public:교통카드", "교통카드", "transport.public", 20),
    ("car.fuel:주유", "주유", "car.fuel", 10),
    ("car.fuel:전기차 충전", "전기차 충전", "car.fuel", 20),
    ("car.maintenance:정비", "정비", "car.maintenance", 10),
    ("car.maintenance:타이어", "타이어", "car.maintenance", 20),
    ("car.maintenance:세차", "세차", "car.maintenance", 30),
    ("car.etc:대리운전", "대리운전", "car.etc", 10),
    ("car.etc:운전면허", "운전면허", "car.etc", 20),
    ("car.etc:자동차 판매·서비스", "자동차 판매·서비스", "car.etc", 30),
    ("car.etc:이륜차", "이륜차", "car.etc", 40),
    ("car.etc:등록·검사", "등록·검사", "car.etc", 50),
    ("books.store:만화", "만화", "books.store", 10),
    ("books.store:해외 서점", "해외 서점", "books.store", 20),
    ("books.store:출판사", "출판사", "books.store", 30),
    ("books.ebook:웹툰", "웹툰", "books.ebook", 10),
    ("books.ebook:웹소설", "웹소설", "books.ebook", 20),
    ("books.ebook:전자책", "전자책", "books.ebook", 30),
    ("dues.gift:모바일 교환권", "모바일 교환권", "dues.gift", 10),
    ("salary.parttime:일용직", "일용직", "salary.parttime", 10),
    ("salary.parttime:급여 선지급", "급여 선지급", "salary.parttime", 20),
    ("salary.parttime:공공 일자리", "공공 일자리", "salary.parttime", 30),
    ("salary.parttime:근로장학", "근로장학", "salary.parttime", 40),
    ("salary.parttime:선거 사무", "선거 사무", "salary.parttime", 50),
    ("other_income.sale:중고차", "중고차", "other_income.sale", 10),
    ("other_income.sale:폐차·고물", "폐차·고물", "other_income.sale", 20),
    ("other_income.sale:귀금속·명품", "귀금속·명품", "other_income.sale", 30),
    ("other_income.sale:중고 의류", "중고 의류", "other_income.sale", 40),
    ("other_income.gig:배달·운송", "배달·운송", "other_income.gig", 10),
    ("other_income.gig:광고 수익", "광고 수익", "other_income.gig", 20),
    ("other_income.gig:판매 정산", "판매 정산", "other_income.gig", 30),
    ("other_income.gig:제휴·체험단", "제휴·체험단", "other_income.gig", 40),
    ("other_income.gig:재능·외주 중개", "재능·외주 중개", "other_income.gig", 50),
    ("other_income.gig:데이터·번역 작업", "데이터·번역 작업", "other_income.gig", 60),
    ("other_income.gig:돌봄·가사", "돌봄·가사", "other_income.gig", 70),
    ("other_income.gig:설문·리서치", "설문·리서치", "other_income.gig", 80),
    ("other_income.gig:저작권료", "저작권료", "other_income.gig", 90),
    ("other_income.gig:사례비·원고료", "사례비·원고료", "other_income.gig", 100),
    ("other_income.gig:방송·창작 후원", "방송·창작 후원", "other_income.gig", 110),
    ("other_income.support:복지 급여", "복지 급여", "other_income.support", 10),
    ("other_income.support:출산·양육", "출산·양육", "other_income.support", 20),
    ("other_income.support:고용보험 급여", "고용보험 급여", "other_income.support", 30),
    ("other_income.support:취업 지원", "취업 지원", "other_income.support", 40),
    ("other_income.support:산재·체불 지원", "산재·체불 지원", "other_income.support", 50),
    ("other_income.support:공공기관 환급", "공공기관 환급", "other_income.support", 60),
    ("other_income.support:장학금", "장학금", "other_income.support", 70),
    ("other_income.support:보훈", "보훈", "other_income.support", 80),
    ("other_income.support:소상공인 지원", "소상공인 지원", "other_income.support", 90),
    ("other_income.support:에너지·환경", "에너지·환경", "other_income.support", 100),
    ("other_income.support:교통비 환급", "교통비 환급", "other_income.support", 110),
    ("other_income.support:청년 지원", "청년 지원", "other_income.support", 120),
    ("other_income.support:지자체", "지자체", "other_income.support", 130),
    ("other_income.support:농업 지원", "농업 지원", "other_income.support", 140),
    ("other_income.support:재난 지원", "재난 지원", "other_income.support", 150),
    ("other_income.support:자산형성 지원", "자산형성 지원", "other_income.support", 160),
    ("other_income.support:예비군 보상", "예비군 보상", "other_income.support", 170),
    ("other_income.prize:복권·토토", "복권·토토", "other_income.prize", 10),
    ("other_income.prize:앱테크", "앱테크", "other_income.prize", 20),
    ("other_income.prize:이벤트·포상", "이벤트·포상", "other_income.prize", 30),
]
# 뱅크샐러드 분류(종류, 대분류, 소분류) -> 새 카테고리, 원래 카테고리
MAP_MOVES = [
    ("지출", "카페/간식", None, "food.cafe", "food"),
    ("지출", "주거/통신", "휴대폰", "telecom.mobile", "telecom"),
    ("지출", "주거/통신", "인터넷", "telecom.internet", "telecom"),
]

VIEW_HEAD = """
    s.id AS split_id,
    t.id AS txn_id,
    t.occurred_at,
    t.occurred_date,
    to_char(t.occurred_date, 'YYYY-MM') AS month,
    t.source_type,
    t.source_major,
    t.source_minor,
    t.description,
    s.amount,
    s.nature,
    s.nature_source,
    s.nature_reason,"""
VIEW_CHANNEL = """
    t.instrument_id,
    i.display_name AS instrument_name,
    i.kind AS instrument_kind,
    CASE
        WHEN ci.kind IN ('credit_card', 'check_card') THEN 'card'
        WHEN ci.kind IN ('account', 'savings') THEN 'account'
        WHEN ci.kind IN ('pay_usage', 'pay_balance') THEN 'pay'
        ELSE 'other'
    END AS channel"""
VIEW_FROM = """
FROM txn_split s
JOIN txn t ON t.id = s.txn_id
JOIN instrument i ON i.id = t.instrument_id
JOIN instrument ci ON ci.id = COALESCE(s.channel_instrument_id, t.instrument_id)
LEFT JOIN category c ON c.id = s.category_id"""
# 앞의 열은 그대로 두고 카테고리만 대분류로 묶는다. 고른 카테고리와 중분류는 뒤에 더한다.
NEW_VIEW = f"""
CREATE OR REPLACE VIEW report_lines AS
SELECT{VIEW_HEAD}
    COALESCE(p2.id, p1.id, s.category_id) AS category_id,
    COALESCE(p2.key, p1.key, c.key) AS category_key,
    COALESCE(p2.name, p1.name, c.name) AS category_name,{VIEW_CHANNEL},
    s.category_id AS leaf_category_id,
    c.key AS leaf_category_key,
    c.name AS leaf_category_name,
    CASE WHEN p2.id IS NOT NULL THEN p1.key WHEN p1.id IS NOT NULL THEN c.key END AS middle_category_key,
    CASE WHEN p2.id IS NOT NULL THEN p1.name WHEN p1.id IS NOT NULL THEN c.name END AS middle_category_name{VIEW_FROM}
LEFT JOIN category p1 ON p1.id = c.parent_id
LEFT JOIN category p2 ON p2.id = p1.parent_id
WHERE t.status = 'active'
"""
OLD_VIEW = f"""
CREATE VIEW report_lines AS
SELECT{VIEW_HEAD}
    s.category_id,
    c.key AS category_key,
    c.name AS category_name,{VIEW_CHANNEL}{VIEW_FROM}
WHERE t.status = 'active'
"""
CHILD_TO_ROOT = (
    "SELECT c.id AS source, COALESCE(p2.id, p1.id) AS target FROM category c "
    "JOIN category p1 ON p1.id = c.parent_id LEFT JOIN category p2 ON p2.id = p1.parent_id"
)


def _move_map(connection, column: str) -> None:
    connection.execute(
        sa.text(
            "UPDATE category_map SET category_id = (SELECT id FROM category WHERE key = :key) "
            "WHERE source_type = :type AND source_major = :major "
            "AND source_minor IS NOT DISTINCT FROM CAST(:minor AS text)"
        ),
        [
            {"type": kind, "major": major, "minor": minor, "key": new if column == "new" else old}
            for kind, major, minor, new, old in MAP_MOVES
        ],
    )


def _repoint(connection, pairs: str, params: dict | None = None) -> None:
    """거래, 규칙, 분류표, 변경 이력이 가리키는 카테고리를 source에서 target으로 옮긴다."""
    for table, column in (("txn_split", "category_id"), ("rule", "set_category_id"), ("category_map", "category_id")):
        connection.execute(
            sa.text(f"UPDATE {table} x SET {column} = m.target FROM ({pairs}) m WHERE x.{column} = m.source"),
            params or {},
        )
    for column in ("old_value", "new_value"):
        connection.execute(
            sa.text(
                f"UPDATE assignment x SET {column} = m.target::text FROM ({pairs}) m "
                f"WHERE x.field = 'category' AND x.{column} = m.source::text"
            ),
            params or {},
        )


def upgrade() -> None:
    connection = op.get_bind()
    for key, name, order, _ in MAJORS:
        # 같은 이름으로 직접 만든 카테고리가 있으면 그것을 대분류로 쓴다. 고른 거래가 그대로 남고 목록에 두 번 나오지 않는다.
        connection.execute(
            sa.text(
                "UPDATE category SET key = :key, sort_order = :sort_order WHERE id = ("
                "SELECT min(id) FROM category WHERE key LIKE 'custom\\_%' AND name = :name AND kind = 'expense' "
                "AND parent_id IS NULL) AND NOT EXISTS (SELECT 1 FROM category WHERE key = :key)"
            ),
            {"key": key, "name": name, "sort_order": order},
        )
        connection.execute(
            sa.text(
                "INSERT INTO category (key, name, kind, sort_order, is_system) "
                "VALUES (:key, :name, 'expense', :sort_order, true) ON CONFLICT (key) DO NOTHING"
            ),
            {"key": key, "name": name, "sort_order": order},
        )
    insert_child = sa.text(
        "INSERT INTO category (key, name, kind, parent_id, sort_order, is_system) "
        "SELECT :key, :name, p.kind, p.id, :sort_order, true FROM category p WHERE p.key = :parent "
        "ON CONFLICT (key) DO NOTHING"
    )
    for rows in (MIDDLES, MINORS):
        connection.execute(insert_child, [dict(zip(("key", "name", "parent", "sort_order"), row)) for row in rows])
    _move_map(connection, "new")
    op.execute(NEW_VIEW)


def downgrade() -> None:
    connection = op.get_bind()
    op.execute("DROP VIEW report_lines")
    op.execute(OLD_VIEW)
    _move_map(connection, "old")
    _repoint(connection, CHILD_TO_ROOT)
    connection.execute(sa.text("DELETE FROM category WHERE parent_id IN (SELECT id FROM category WHERE parent_id IS NOT NULL)"))
    connection.execute(sa.text("DELETE FROM category WHERE parent_id IS NOT NULL"))
    for key, _, _, fallback in MAJORS:
        # 직접 만든 카테고리를 대분류로 썼으면 다시 직접 만든 카테고리로 돌려놓는다
        connection.execute(
            sa.text(
                "UPDATE category SET key = 'custom_' || substr(md5(random()::text), 1, 8), sort_order = 175 "
                "WHERE key = :key AND NOT is_system"
            ),
            {"key": key},
        )
        _repoint(
            connection,
            "SELECT s.id AS source, t.id AS target FROM category s, category t WHERE s.key = :key AND t.key = :fallback",
            {"key": key, "fallback": fallback},
        )
        connection.execute(sa.text("DELETE FROM category WHERE key = :key"), {"key": key})
