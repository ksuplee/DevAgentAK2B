import ipaddress
import socket
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from flask import Flask, render_template, request

app = Flask(__name__)

REQUEST_TIMEOUT = 10  # seconds
MAX_BYTES = 2 * 1024 * 1024  # 2MB
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; MyBriefing/0.1)"}


class FetchError(Exception):
    """사용자에게 보여줄 수 있는 오류 메시지를 담는 예외."""


def normalize_url(raw: str) -> str:
    url = raw.strip()
    if not url:
        raise FetchError("주소를 입력해 주세요.")
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise FetchError("올바른 웹사이트 주소가 아닙니다.")
    return url


def ensure_public_host(url: str) -> None:
    """내부망/로컬 주소 접근을 막는다 (SSRF 방지)."""
    host = urlparse(url).hostname
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise FetchError("주소를 찾을 수 없습니다. 입력한 주소를 확인해 주세요.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise FetchError("내부 네트워크 주소는 사용할 수 없습니다.")


def fetch_page(url: str) -> dict:
    ensure_public_host(url)
    try:
        resp = requests.get(
            url, headers=HEADERS, timeout=REQUEST_TIMEOUT, stream=True
        )
        resp.raise_for_status()
        content = resp.raw.read(MAX_BYTES, decode_content=True)
    except requests.exceptions.Timeout:
        raise FetchError("페이지 응답이 너무 느립니다. 잠시 후 다시 시도해 주세요.")
    except requests.exceptions.HTTPError as e:
        raise FetchError(f"페이지를 불러오지 못했습니다. (HTTP {e.response.status_code})")
    except requests.exceptions.RequestException:
        raise FetchError("페이지를 불러오지 못했습니다. 주소를 확인해 주세요.")

    # 최종 이동한 주소도 공개 주소인지 확인
    if resp.url != url:
        ensure_public_host(resp.url)

    soup = BeautifulSoup(content, "html.parser", from_encoding=resp.encoding)
    return extract(soup, resp.url)


def extract(soup: BeautifulSoup, url: str) -> dict:
    title = soup.title.get_text(strip=True) if soup.title else ""
    if not title:
        h1 = soup.find("h1")
        title = h1.get_text(strip=True) if h1 else "(제목 없음)"

    for tag in soup(["script", "style", "noscript", "nav", "header", "footer",
                     "aside", "form", "iframe", "svg"]):
        tag.decompose()

    root = soup.find("article") or soup.find("main") or soup.body or soup
    lines = [ln.strip() for ln in root.get_text("\n").splitlines()]
    text = "\n".join(ln for ln in lines if ln)

    return {"url": url, "title": title, "text": text}


@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    error = None
    url_value = ""
    if request.method == "POST":
        url_value = request.form.get("url", "")
        try:
            result = fetch_page(normalize_url(url_value))
        except FetchError as e:
            error = str(e)
    return render_template("index.html", result=result, error=error, url_value=url_value)


if __name__ == "__main__":
    app.run(debug=True)
