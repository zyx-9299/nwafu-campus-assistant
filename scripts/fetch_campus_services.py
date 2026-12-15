"""Add calendar, holiday, campus-bus and final-exam information."""

from __future__ import annotations

import hashlib
import re
import sys
from datetime import date
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import crawl  # noqa: E402


TODAY = date.today().isoformat()

CALENDAR_URL = "https://jiaowu.nwsuaf.edu.cn/fwznB/jxrlB/010dd55399bb4860ac0e72a66d1d04b9.htm"
CALENDAR_PDF = "https://jiaowu.nwsuaf.edu.cn/docs/2026-06/0201f0a6b1b241bca1f3bfdcb2694f00.pdf"
BUS_GUIDE_URL = "https://www.nwsuaf.edu.cn/fwzn/cclx/index.htm"
BUS_NEWS_URL = "https://gs.nwsuaf.edu.cn/xwsdB/de991c04c7fc4d97ba2aa79b6f73305d_mobile.htm"
EXAM_FALL_2025_URL = "https://jiaowu.nwsuaf.edu.cn/tzggB/8f96984caa694730a17f1777f9db9f25.htm"
HOLIDAYS = {
    "2026-寒假": "https://office.nwsuaf.edu.cn/tzggB/28649675f91b49cabd1e9b75724c68d4.htm",
    "2026-五一": "https://office.nwsuaf.edu.cn/tzggB/5c0e83efad234ba8899e1948c9525322.htm",
    "2026-元旦": "https://office.nwsuaf.edu.cn/tzggB/d9a97ae3de464baabeb0592d5da1ed36.htm",
    "2026-中秋国庆": "https://ch.nwsuaf.edu.cn/tzgg/97c725dafe06495aa427ff8364a4c49d_mobile.htm",
}
NATIONAL_2027_URL = "https://www.gov.cn/zhengce/zhengceku/202611/content_7085102.htm"


CALENDAR_TEXT = """以下内容根据教务处官方《2026-2027学年校历》整理，完整校历以来源页面为准。

一、秋季学期（2026年9月—2027年1月）
1. 开学报到：
- 研究生新生：9月3日报到，9月4-5日入学教育，9月7日正式上课。
- 本科新生：9月4-5日报到，9月6-20日军训与入学教育，9月21日正式上课。
- 其他学生：9月5-6日报到，9月7日正式上课。
2. 教学检查：9月7-11日开学初教学检查；11月2-6日期中教学检查。
3. 复习考试：2027年1月11-22日。
4. 寒假：2027年1月23日-2月19日；研究生寒假时间由学院和导师根据培养计划妥善安排，教职工寒假执行学校通知。

二、春季学期（2027年2月—7月）
1. 开学报到：2月20-21日报到，2月22日正式上课。
2. 教学检查：2月22-26日开学初教学检查；4月19-23日期中教学检查。
3. 复习考试：2027年6月28日-7月9日。
4. 暑假：2027年7月10日-9月2日。

三、周次对照
秋季学期：第1周9月7-13日；第2周9月14-20日；第3周9月21-27日；第4周9月28日-10月4日；第5周10月5-11日；第6周10月12-18日；第7周10月19-25日；第8周10月26日-11月1日；第9周11月2-8日；第10周11月9-15日；第11周11月16-22日；第12周11月23-29日；第13周11月30日-12月6日；第14周12月7-13日；第15周12月14-20日；第16周12月21-27日；第17周12月28日-1月3日；第18周1月4-10日；第19周1月11-17日；第20周1月18-24日。
春季学期：第1周2月22-28日；第2周3月1-7日；第3周3月8-14日；第4周3月15-21日；第5周3月22-28日；第6周3月29日-4月4日；第7周4月5-11日；第8周4月12-18日；第9周4月19-25日；第10周4月26日-5月2日；第11周5月3-9日；第12周5月10-16日；第13周5月17-23日；第14周5月24-30日；第15周5月31日-6月6日；第16周6月7-13日；第17周6月14-20日；第18周6月21-27日；第19周6月28日-7月4日；第20周7月5-11日。

四、其他
特色教学学期与春秋学期灵活组合，以学院具体安排为准。
"""


NATIONAL_2027_TEXT = """国务院办公厅关于2027年部分节假日安排的通知（国办发明电〔2026〕10号），2026年11月5日发布：
一、元旦：1月1日（周五）至3日（周日）放假，共3天。
二、春节：2月5日（农历除夕、周五）至13日（农历正月初八、周六）放假调休，共9天。1月31日（周日）、2月14日（周日）上班。
三、清明节：4月3日（周六）至5日（周一）放假，共3天。
四、劳动节：5月1日（周六）至5日（周三）放假调休，共5天。5月8日（周六）上班。
五、端午节：6月9日（周三）放假，共1天。
六、中秋节：9月15日（周三）放假，共1天。
七、国庆节：10月1日（周五）至7日（周四）放假调休，共7天。9月26日（周日）、10月9日（周六）上班。
以上为国务院办公厅全国安排；学校具体放假调休和教学安排以学校官方通知为准。
"""


def doc_id(url: str, title: str) -> str:
    return hashlib.sha1((url + title).encode("utf-8")).hexdigest()[:16]


def custom_html_document(
    fetcher: crawl.PoliteFetcher,
    url: str,
    title: str,
    source: str,
    section: str,
    selector: str | None = None,
    published_at: str | None = None,
) -> dict | None:
    r = fetcher.get(url)
    if r is None:
        return None
    html = crawl.decode_response(r)
    if selector:
        soup = BeautifulSoup(html, "html.parser")
        el = soup.select_one(selector)
        body = crawl.clean_multiline(el.get_text("\n", strip=True)) if el else ""
        pub = published_at
    else:
        extracted_title, body, pub, _attachments = crawl.extract_article(html, url, title)
        if extracted_title:
            title = extracted_title
        if published_at:
            pub = published_at
    if len(body) < 60:
        print("SHORT-SKIP", len(body), title[:60])
        return None
    return {
        "id": doc_id(url, title),
        "title": title,
        "url": url,
        "source": source,
        "section": section,
        "published_at": pub,
        "fetched_at": TODAY,
        "text": body,
        "chars": len(body),
        "attachments": [],
    }


def manual_document(
    title: str, url: str, source: str, section: str, text: str, published_at: str | None
) -> dict:
    return {
        "id": doc_id(url, title),
        "title": title,
        "url": url,
        "source": source,
        "section": section,
        "published_at": published_at,
        "fetched_at": TODAY,
        "text": text.strip(),
        "chars": len(text.strip()),
        "attachments": [{"title": "官方原始 PDF", "url": CALENDAR_PDF, "name": "2026-2027学年校历.pdf", "chars": 0}]
        if url == CALENDAR_URL
        else [],
    }


def main() -> None:
    fetcher = crawl.PoliteFetcher(delay=0.4)
    seen = crawl.load_seen()
    saved = 0

    def save(doc: dict | None) -> None:
        nonlocal saved
        if not doc or doc["url"] in seen:
            return
        crawl.append_jsonl(crawl.OUT_FILE, doc)
        seen.add(doc["url"])
        saved += 1
        print("SAVED", doc["chars"], doc["title"][:80])

    save(
        manual_document(
            "2026-2027学年校历（含寒暑假、开学、考试时间）",
            CALENDAR_URL,
            "教务处（2026-2027学年校历）",
            "校历与放假",
            CALENDAR_TEXT,
            "2026-06-12",
        )
    )

    bus_guide = custom_html_document(
        fetcher,
        BUS_GUIDE_URL,
        "校车/校园公交：西农大教育专线校内站点及时刻表",
        "学校官网（服务指南·乘车路线）",
        "校园出行",
        selector=".page_article",
    )
    if bus_guide:
        bus_guide["title"] = "校车/校园公交：西农大教育专线校内站点及时刻表"
        bus_guide["published_at"] = None
    save(bus_guide)

    bus_news = custom_html_document(
        fetcher,
        BUS_NEWS_URL,
        "西农大教育专线试运行：站点、票价与运营时间（2024）",
        "学校新闻网",
        "校园出行",
        published_at="2024-04-22",
    )
    if bus_news:
        bus_news["title"] = "西农大教育专线试运行：站点、票价与运营时间（2024）"
    save(bus_news)

    exam = custom_html_document(
        fetcher,
        EXAM_FALL_2025_URL,
        "2025-2026学年秋季学期期末考试有关事项特别提醒",
        "教务处",
        "考试安排",
        published_at="2026-01-08",
    )
    save(exam)

    for key, url in HOLIDAYS.items():
        title = {
            "2026-寒假": "关于2026年寒假安排的通知",
            "2026-五一": "关于2026年“五一”劳动节放假及执行夏季作息时间的通知",
            "2026-元旦": "关于2026年元旦放假的通知",
            "2026-中秋国庆": "关于2026年中秋节、国庆节放假安排的通知",
        }[key]
        source = (
            "人文社会发展学院（学校放假通知转载）"
            if key == "2026-中秋国庆"
            else "党委校长办公室"
        )
        doc = custom_html_document(fetcher, url, title, source, "校历与放假")
        if doc:
            doc["title"] = title
        save(doc)

    save(
        manual_document(
            "国务院办公厅关于2027年部分节假日安排的通知",
            NATIONAL_2027_URL,
            "国务院办公厅（中国政府网）",
            "校历与放假",
            NATIONAL_2027_TEXT,
            "2026-11-05",
        )
    )
    print("DONE saved", saved)


if __name__ == "__main__":
    main()
