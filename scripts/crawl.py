"""Collect public official documents for the NWAFU campus-policy assistant.

Only public pages on official *.nwafu.edu.cn / *.nwsuaf.edu.cn hosts are
collected. The crawler is intentionally small, single-threaded and polite:
it sleeps between requests, checks robots.txt, does not log in, does not
follow external links, and stores only public policy/notice documents.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import re
import time
import warnings
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser
import xml.etree.ElementTree as ET

import pdfplumber
import requests
from bs4 import BeautifulSoup

warnings.filterwarnings("ignore")
logging.getLogger("pdfminer").setLevel(logging.ERROR)
logging.getLogger("pdfplumber").setLevel(logging.ERROR)


ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
OUT_FILE = RAW_DIR / "documents.jsonl"
CANDIDATES_FILE = RAW_DIR / "candidates.json"
SUMMARY_FILE = RAW_DIR / "crawl_summary.json"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.5",
    "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
}
DELAY = 1.0
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
MAX_PDF_PAGES = 80


def is_official(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "nwafu.edu.cn" or host == "nwsuaf.edu.cn" or host.endswith(
        ".nwafu.edu.cn"
    ) or host.endswith(".nwsuaf.edu.cn")


class PoliteFetcher:
    def __init__(self, delay: float = DELAY) -> None:
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.delay = delay
        self.robots: dict[str, RobotFileParser | None] = {}
        self.last_request = 0.0

    def _wait(self) -> None:
        elapsed = time.time() - self.last_request
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)
        self.last_request = time.time()

    def _robots(self, url: str) -> RobotFileParser | None:
        parsed = urlparse(url)
        host_key = f"{parsed.scheme}://{parsed.netloc}"
        if host_key in self.robots:
            return self.robots[host_key]
        rp = RobotFileParser()
        rp.set_url(urljoin(host_key, "/robots.txt"))
        try:
            self._wait()
            r = self.session.get(rp.url, timeout=15)
            if r.status_code == 200:
                rp.parse(r.text.splitlines())
            else:
                # No robots file: treat as allow-all for public pages.
                rp.parse([])
            self.robots[host_key] = rp
        except Exception:
            self.robots[host_key] = None
        return self.robots[host_key]

    def allowed(self, url: str) -> bool:
        rp = self._robots(url)
        if rp is None:
            return True
        try:
            return rp.can_fetch("*", url)
        except Exception:
            return True

    def get(self, url: str, timeout: int = 25) -> requests.Response | None:
        if not is_official(url):
            return None
        if not self.allowed(url):
            print("ROBOTS-SKIP", url)
            return None
        self._wait()
        for attempt in range(3):
            try:
                r = self.session.get(url, timeout=timeout, allow_redirects=True)
                if r.status_code == 200:
                    return r
                if r.status_code in (404, 403):
                    print("HTTP", r.status_code, url)
                    return None
                time.sleep(1.5 * (attempt + 1))
            except requests.RequestException as exc:
                print("FETCH-ERROR", type(exc).__name__, url[:120])
                time.sleep(1.5 * (attempt + 1))
        return None


def decode_response(r: requests.Response) -> str:
    enc = r.apparent_encoding or r.encoding or "utf-8"
    try:
        return r.content.decode(enc, errors="ignore")
    except Exception:
        return r.text


def clean_inline(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def clean_multiline(text: str) -> str:
    lines: list[str] = []
    drop_exact = {
        "打印",
        "关闭",
        "关闭窗口",
        "分享到",
        "分享",
        "上一条",
        "下一条",
        "返回顶部",
        "扫一扫在手机打开当前页",
        "【打印本页】",
        "【关闭窗口】",
    }
    for line in (text or "").replace("\xa0", " ").splitlines():
        line = re.sub(r"[ \t]+", " ", line).strip()
        if not line or line in drop_exact:
            continue
        if re.fullmatch(r"(发布时间|发布日期|发布日期：|浏览：|浏览次数|点击：)[:：\s\d]*", line):
            continue
        lines.append(line)
    out = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def extract_date(text: str) -> str | None:
    patterns = [
        r"(?:发布日期|发布时间|时间|日期)[：:\s]*((?:19|20)\d{2})[-年/.](\d{1,2})[-月/.](\d{1,2})日?",
        r"((?:19|20)\d{2})[-/.](\d{1,2})[-/.](\d{1,2})",
        r"((?:19|20)\d{2})年(\d{1,2})月(\d{1,2})日",
    ]
    for pat in patterns:
        m = re.search(pat, text or "")
        if m:
            y, mo, d = (int(x) for x in m.groups())
            try:
                return date(y, mo, d).isoformat()
            except ValueError:
                pass
    return None


def strip_site_title(title: str) -> str:
    title = clean_inline(title)
    for sep in [" - 西北农林科技大学", "_西北农林科技大学", "—西北农林科技大学", " - 西北农林科技大学"]:
        if title.endswith(sep):
            title = title[: -len(sep)].strip()
    return title


def pdf_text(data: bytes) -> str:
    try:
        pages: list[str] = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages[:MAX_PDF_PAGES]:
                pages.append(page.extract_text() or "")
        return clean_multiline("\n".join(pages))
    except Exception as exc:
        print("PDF-ERROR", type(exc).__name__, str(exc)[:120])
        return ""


def docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            xml = zf.read("word/document.xml")
        root = ET.fromstring(xml)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        paras: list[str] = []
        for p in root.findall(".//w:p", ns):
            texts = [t.text or "" for t in p.findall(".//w:t", ns)]
            line = "".join(texts).strip()
            if line:
                paras.append(line)
        return clean_multiline("\n".join(paras))
    except Exception as exc:
        print("DOCX-ERROR", type(exc).__name__, str(exc)[:120])
        return ""


def extract_attachment_text(fetcher: PoliteFetcher, url: str) -> tuple[str, str]:
    r = fetcher.get(url)
    if r is None:
        return "", ""
    ctype = (r.headers.get("content-type") or "").lower()
    content = r.content or b""
    if len(content) > MAX_ATTACHMENT_BYTES:
        print("TOO-BIG", url)
        return "", ""
    name = clean_inline(r.headers.get("content-disposition", "")) or Path(urlparse(url).path).name
    low_path = urlparse(url).path.lower()
    if ".pdf" in low_path or "pdf" in ctype:
        return pdf_text(content), name
    if ".docx" in low_path or "wordprocessingml" in ctype:
        return docx_text(content), name
    # Old .doc/.xls files are skipped (binary formats are not reliably parseable here).
    return "", name


def extract_article(
    html: str, url: str, title_hint: str = ""
) -> tuple[str, str, str | None, list[tuple[str, str]]]:
    soup = BeautifulSoup(html, "html.parser")
    host = (urlparse(url).hostname or "").lower()

    if "jiaowu.nwsuaf.edu.cn" in host or "job.nwsuaf.edu.cn" in host:
        title_el = soup.select_one("h2.t") or soup.select_one("h1")
        content_el = soup.select_one("div.article2") or soup.select_one(".article") or soup.select_one("#sortmain")
        info_el = soup.select_one("div.info") or soup.select_one(".info")
        info_text = info_el.get_text(" ", strip=True) if info_el else ""
    elif "yjshy.nwsuaf.edu.cn" in host:
        title_el = soup.select_one(".sort_rightcont2 h1") or soup.select_one("h1")
        content_el = soup.select_one("#articleDiv") or soup.select_one(".cont")
        info_el = soup.select_one(".sort_rightcont2 h2") or soup.select_one("h2")
        info_text = info_el.get_text(" ", strip=True) if info_el else ""
    else:
        title_el = None
        for h in soup.find_all(["h1", "h2"]):
            t = clean_inline(h.get_text(" ", strip=True))
            if 6 <= len(t) <= 100 and not any(x in t for x in ["菜单", "首页", "当前位置", "»"]):
                title_el = h
                break
        if title_el is None:
            title_el = soup.select_one("h1") or soup.select_one(".article-title") or soup.title
        content_el = (
            soup.select_one("#vsb_content")
            or soup.select_one(".v_news_content")
            or soup.select_one(".article-content")
            or soup.select_one("#articleDiv")
            or soup.select_one("#article")
            or soup.select_one("#content")
            or soup.select_one(".content")
            or soup.select_one(".cont")
            or soup.select_one(".article")
            or soup.select_one(".sort_right2")
            or soup.select_one(".sort_rightcont2")
            or soup.select_one("#sortmain")
            or soup.select_one("main")
        )
        info_el = soup.select_one(".info") or soup.select_one(".publish-time") or soup.select_one(".time")
        info_text = info_el.get_text(" ", strip=True) if info_el else ""

    title = clean_inline(title_el.get_text(" ", strip=True)) if title_el else ""
    if not title:
        t = soup.find("title")
        title = strip_site_title(t.get_text(" ", strip=True) if t else "")
    if clean_inline(title_hint) and (not title or title in {"菜单", "首页", "通知公告", "规章制度"} or len(title) < 4):
        title = clean_inline(title_hint)
    title = strip_site_title(title)
    if not title:
        title = "未命名文档"

    attachments: list[tuple[str, str]] = []
    # Collect attachments BEFORE removing the attachment block from the body.
    scan_roots = [r for r in [content_el, soup] if r is not None]
    for root in scan_roots:
        for a in root.find_all("a", href=True):
            href = urljoin(url, a["href"].strip())
            if re.search(r"\.(pdf|docx|doc|xlsx?|zip)(\?|$)", href, re.I):
                att_title = clean_inline(a.get_text(" ", strip=True)) or Path(urlparse(href).path).name
                if (href, att_title) not in attachments:
                    attachments.append((href, att_title))
        # Some articles embed the full policy PDF in an iframe viewer.
        for frame in root.find_all(["iframe", "embed", "object"]):
            raw_src = (
                frame.get("data-src")
                or frame.get("src")
                or frame.get("data")
                or ""
            )
            if not raw_src:
                continue
            href = urljoin(url, raw_src.strip())
            if re.search(r"\.(pdf|docx|doc|xlsx?|zip)(\?|$)", href, re.I):
                att_title = "页面正文 PDF"
                if (href, att_title) not in attachments:
                    attachments.append((href, att_title))
        if attachments:
            break

    if content_el is not None:
        # Remove title/date/attachment chrome before reading the body.
        for sel in ["h1", "h2", ".info", "#fujian", ".share", ".sharediv", ".print", ".editor"]:
            for el in content_el.select(sel):
                el.decompose()
        content_text = clean_multiline(content_el.get_text("\n", strip=True))
    else:
        content_text = ""

    pub = extract_date(info_text)
    if not pub:
        # Try a date near the title in the body.
        pub = extract_date(content_text[:600])
    if not pub:
        # Some college templates put the date in a small header above the body.
        pub = extract_date(soup.get_text(" ", strip=True)[:5000])
    return title, content_text, pub, attachments


def extract_listing(html: str, base_url: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("javascript:", "#")):
            continue
        full = urljoin(base_url, href)
        if not is_official(full):
            continue
        title = clean_inline(a.get_text(" ", strip=True))
        if not title or full in seen:
            continue
        if title in {"首页", "网站首页", "联系我们", "English", "常用链接", "友情链接"}:
            continue
        if re.search(r"(管理系统|教学平台|信息服务平台|虚拟仿真实验教学平台|实践教学与质量工程平台|网络教学平台)$", title):
            continue
        # Skip navigation/pagination/wiki entries.
        low = full.lower()
        if any(x in low for x in ["/index", "javascript", "login", "search"]):
            # index pages are not articles; allow only non-index .pdf links
            if not re.search(r"\.(pdf|docx|doc|xlsx?)(\?|$)", low):
                continue
        if len(title) < 5:
            continue
        seen.add(full)
        out.append((title, full))
    return out


def page_urls(listing: str, max_pages: int) -> list[str]:
    base = listing
    pages = [base]
    for i in range(1, max_pages):
        if base.endswith("index.htm"):
            pages.append(base[:-len("index.htm")] + f"index{i}.htm")
        elif base.endswith("index.html"):
            pages.append(base[:-len("index.html")] + f"index{i}.html")
        else:
            break
    return pages


JWC_KEYWORDS = [
    "学籍", "转专业", "辅修", "学分", "选课", "考试", "四六级", "外语", "成绩",
    "免修", "重修", "缓考", "补考", "毕业", "学位", "推免", "推荐免试", "保研",
    "学籍清理", "注册", "培养方案", "课程", "毕业论文", "实习", "实践", "竞赛",
    "创新", "创业", "学业预警", "导师", "休学", "复学", "转学", "退学", "学历",
    "学位证", "毕业证", "校历", "专业分流", "选修", "体育", "体测", "质量评价",
    "免试", "申诉", "处分", "作弊", "学术不端", "学分认定", "课程考试", "期末考试",
    "期中考试", "课程考核", "成绩单", "学信网", "图像信息采集", "预毕业",
]
JWC_EXCLUDE = [
    "采购", "成交", "招标", "印刷", "服装", "设备", "实验室安全", "值班",
    "教师", "岗前培训", "教学创新", "课程思政", "专业认证", "教学研究", "教学成果",
    "教指委", "监考", "考务人员", "大赛", "比赛", "申报", "评审", "公示", "名单",
    "招生宣传", "报告会", "学术报告", "培训", "抽检", "成人教育", "本科招生",
]

YJS_KEYWORDS = [
    "学籍", "注册", "课程", "选课", "考试", "成绩", "培养", "学位", "答辩", "论文",
    "开题", "中期", "毕业", "预毕业", "招生", "推免", "复试", "录取", "奖学金",
    "奖助", "助学金", "助学贷款", "困难", "三助", "资助", "转导师", "休学", "复学",
    "退学", "联合培养", "国际交流", "学信网", "人像", "图像", "电子注册", "学历",
    "证书", "学位证", "毕业证", "实践", "项目制", "外语", "免修", "缓考", "重修",
    "硕博连读", "专业学位", "学术学位", "优秀毕业生", "评优", "评奖", "招生简章",
]
YJS_EXCLUDE = ["论坛", "讲座", "报告会", "采购", "成交", "审计", "党支部", "党课", "考核测评", "干部"]
YJS_EXCLUDE += [
    "大赛", "竞赛", "比赛", "论坛", "讲座", "报告", "宣讲", "招聘", "交换",
    "立项", "结题", "申报", "评审", "公示", "名单", "会议", "研讨会", "博士后",
    "学术报告", "培训", "工作坊", "交流", "创新训练", "项目库", "专家",
]

JOB_KEYWORDS = [
    "三方", "三方协议", "档案", "报到证", "派遣", "落户", "户口", "选调", "基层",
    "西部", "征兵", "入伍", "推荐表", "去向登记", "去向", "违约", "签约", "手续",
    "就业创业", "就业政策", "求职创业补贴", "求职陷阱", "就业安全", "就业统计",
    "登记", "公务员", "事业单位", "军队文职", "国际组织", "选调生", "生源信息",
    "定向", "选聘", "村官", "社区", "就业困难", "帮扶", "宏志助航", "志愿服务",
    "特岗", "三支一扶", "应征", "就业质量", "毕业去向", "就业指导", "职业生涯",
    "就业能力", "就业推荐", "就业协议", "报到", "基层就业",
]
JOB_EXCLUDE = [
    "采购", "成交", "值班", "招聘会", "宣讲", "双选", "邀请函", "招标", "中标",
    "招聘活动", "校园招聘", "岗位", "企业", "公司", "人社", "教育局", "培训班",
    "职业规划大赛", "大赛", "比赛", "公示", "名单", "调研",
]


@dataclass
class Section:
    key: str
    source: str
    label: str
    listing: str
    max_pages: int
    keywords: list[str] | None
    exclude: list[str] | None = None
    max_docs: int = 120
    allow_external: bool = False

    def page_urls(self) -> list[str]:
        return page_urls(self.listing, self.max_pages)


SECTIONS = [
    Section(
        "jwc_tzgg", "教务处", "通知公告",
        "https://jiaowu.nwsuaf.edu.cn/tzggB/index.htm", 25,
        JWC_KEYWORDS, JWC_EXCLUDE, max_docs=80,
    ),
    Section(
        "jwc_gzzd", "教务处", "规章制度",
        "https://jiaowu.nwsuaf.edu.cn/gzzdB/index.htm", 6,
        None, ["实验室", "采购", "安全", "消防", "资产", "教室"], max_docs=100,
    ),
    Section(
        "yjs_tzgg", "研究生院", "通知公告",
        "https://yjshy.nwsuaf.edu.cn/tzgg/index.htm", 20,
        YJS_KEYWORDS, YJS_EXCLUDE, max_docs=100,
    ),
    Section(
        "yjs_glgd", "研究生院", "制度与流程",
        "https://yjshy.nwsuaf.edu.cn/glgd/index.htm", 3,
        None, None, max_docs=60,
    ),
    Section(
        "job_tzgg", "就业指导中心", "通知公告",
        "https://job.nwsuaf.edu.cn/xwgg/tzgg/index.htm", 8,
        JOB_KEYWORDS, JOB_EXCLUDE, max_docs=40,
    ),
    Section(
        "job_jyzc", "就业指导中心", "就业政策",
        "https://job.nwsuaf.edu.cn/xtszl/jyzcE/index.htm", 2,
        None, None, max_docs=40,
    ),
]

# Official college pages that carry copies of the central student-aid policies
# (the xuegong.nwafu.edu.cn article listing itself blocks automated requests).
EXTRA_PAGES: list[tuple[str, str, str, str]] = [
    (
        "学工在线",
        "学生资助",
        "学生资助管理中心简介",
        "https://xuegong.nwafu.edu.cn/xszz/zxjj3/index.htm",
    ),
    (
        "学生资助（学院官网）",
        "奖助与资助",
        "西北农林科技大学本科生国家奖学金评定办法",
        "https://hxyyxy.nwafu.edu.cn/cyxz/gzzd/xsgl2/5d7f8965dda644fda3ccfcd33a051a32.htm",
    ),
    (
        "学生资助（学院官网）",
        "奖助与资助",
        "国家助学金评定办法",
        "https://ylxy.nwafu.edu.cn/pub/fjylyzxy/xsgz/jzxj/432586.htm",
    ),
    (
        "学生资助（学校官网）",
        "奖助与资助",
        "西北农林科技大学学生资助工作管理办法",
        "https://ifa.nwsuaf.edu.cn/xsgz/gzzd/7607113297624e5b8679436968b30ac7.htm",
    ),
    (
        "学生资助（学院官网）",
        "奖助与资助",
        "关于开展2026-2027学年家庭经济困难本科生认定工作的通知",
        "https://cxsy.nwafu.edu.cn/xxdt/tzgg/7da1bcecc5a34c819fb6fedc2de5c7da.htm",
    ),
    (
        "学生资助（学院官网）",
        "奖助与资助",
        "关于开展2026-2027学年本科生各类奖助学金评定工作的通知",
        "https://cem.nwafu.edu.cn/pub/jgxy/tzgg/d6a692fa462745e0bfaa353765965111.htm",
    ),
    (
        "学生资助（学院官网）",
        "奖助与资助",
        "关于开展2026年本科生国家奖学金等4项奖学金评定工作的通知",
        "https://sjxy.nwsuaf.edu.cn/tzggB/efa96acc4df24bd29ca9bda9f2604461.htm",
    ),
    (
        "学生资助（学院官网）",
        "奖助与资助",
        "关于开展2026-2027学年校园地国家助学贷款工作的通知",
        "https://cem.nwafu.edu.cn/pub/jgxy/tzgg/dec246e1e00848aabdcddeaf3f6e7757.htm",
    ),
]


def load_seen() -> set[str]:
    seen: set[str] = set()
    if OUT_FILE.exists():
        for line in OUT_FILE.read_text(encoding="utf-8").splitlines():
            try:
                seen.add(json.loads(line)["url"])
            except Exception:
                continue
    return seen


def append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def doc_id(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def title_matches(title: str, section: Section) -> bool:
    if section.keywords is None:
        ok = True
    else:
        ok = any(k in title for k in section.keywords)
    if ok and section.exclude:
        ok = not any(k in title for k in section.exclude)
    return ok


def build_document(
    fetcher: PoliteFetcher, title_hint: str, url: str, source: str, section_label: str
) -> dict | None:
    r = fetcher.get(url)
    if r is None:
        return None
    ctype = (r.headers.get("content-type") or "").lower()
    path_low = urlparse(url).path.lower()
    fetched_at = date.today().isoformat()
    attachments: list[dict] = []

    if ".pdf" in path_low or "application/pdf" in ctype:
        text = pdf_text(r.content or b"")
        title = title_hint
        pub = None
    else:
        html = decode_response(r)
        title, body, pub, att_links = extract_article(html, url, title_hint)
        text = body
        if len(att_links) > 6:
            att_links = att_links[:6]
        for att_url, att_title in att_links:
            att_text, att_name = extract_attachment_text(fetcher, att_url)
            attachments.append(
                {"title": att_title, "url": att_url, "name": att_name, "chars": len(att_text)}
            )
            if att_text:
                text += f"\n\n【附件：{att_title}】\n{att_text}"

    text = clean_multiline(text)
    if len(text) < 120:
        print("SHORT-SKIP", len(text), url[:120], title[:50])
        return None
    if not title:
        title = title_hint
    return {
        "id": doc_id(url),
        "title": title,
        "url": url,
        "source": source,
        "section": section_label,
        "published_at": pub,
        "fetched_at": fetched_at,
        "text": text,
        "chars": len(text),
        "attachments": attachments,
    }


def crawl_section(fetcher: PoliteFetcher, section: Section, seen: set[str], list_only: bool = False) -> tuple[int, list[dict]]:
    candidates: list[dict] = []
    for page in section.page_urls():
        r = fetcher.get(page)
        if r is None:
            continue
        items = extract_listing(decode_response(r), page)
        for title, link in items:
            if link in seen:
                continue
            if not title_matches(title, section):
                continue
            candidates.append({
                "title": title,
                "url": link,
                "source": section.source,
                "section": section.label,
            })
            seen.add(link)
            if len(candidates) >= section.max_docs:
                break
        if len(candidates) >= section.max_docs:
            break
    print(f"SECTION {section.key}: {len(candidates)} candidates")
    if list_only:
        return len(candidates), candidates
    docs: list[dict] = []
    for item in candidates:
        doc = build_document(
            fetcher, item["title"], item["url"], section.source, section.label
        )
        if doc:
            append_jsonl(OUT_FILE, doc)
            docs.append(doc)
    print(f"SECTION {section.key}: saved {len(docs)} docs")
    return len(candidates), candidates


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--list-only", action="store_true")
    parser.add_argument("--limit-sections", default="")
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    fetcher = PoliteFetcher()
    seen = load_seen()
    report: dict = {"sections": {}, "extra": {}}
    all_candidates: list[dict] = []

    keys = [k for k in args.limit_sections.split(",") if k] or None
    for section in SECTIONS:
        if keys and section.key not in keys:
            continue
        n, candidates = crawl_section(fetcher, section, seen, list_only=args.list_only)
        report["sections"][section.key] = {"candidates": n}
        all_candidates.extend(candidates)

    if not args.list_only:
        for source, label, title_hint, url in EXTRA_PAGES:
            if url in seen:
                continue
            doc = build_document(fetcher, title_hint, url, source, label)
            if doc:
                append_jsonl(OUT_FILE, doc)
                report["extra"][url] = "saved"
            else:
                report["extra"][url] = "skipped"

    CANDIDATES_FILE.write_text(
        json.dumps(all_candidates, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    SUMMARY_FILE.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("DONE", json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
