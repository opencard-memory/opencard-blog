# OpenCard Blog

`https://blog.opencard.uk` — OpenCard 공식 기술 블로그. 홈서버·클라우드·통합 계정·오픈소스·안드로이드 개방성에 관한 글을 **한국어와 영어로 동시에** 제공하는 정적 사이트이며, Cloudflare Worker 하나(`opencard-blog`)로 배포됩니다.

## 주요 기능

- **게시물 9편 (KO + EN)** — 제목·요약·본문 모두 한국어/영어 완비, 글별 고유 URL:
  - `/posts/{slug}/` (KO) · `/en/posts/{slug}/` (EN)
- **블로그 UX**
  - 카테고리 칩 필터 · 태그 칩 필터 · 실시간 검색(제목·요약·태그·본문, 다중 단어 AND 검색, `/` 단축키, `Esc` 초기화)
  - 필터·검색 상태를 URL 쿼리(`?q=&category=&tag=`)에 반영해 링크 공유 가능
  - 글별 읽기 시간 자동 계산(한국어 글자 수 / 영어 단어 수 기준) 및 카드·본문·JSON-LD에 표시
  - 데스크톱 sticky 목차(TOC) + 스크롤 위치 하이라이트, 모바일에서는 본문 앞 목차 카드
  - 글 공유: 링크 복사(클립보드 + 토스트), X, Facebook, 모바일 네이티브 공유(`navigator.share`)
  - 읽기 진행률 바
  - RSS 피드: `/rss.xml` (KO+EN 전체 16개 아이템, `content:encoded` 포함), `/en/rss.xml` (영어 전용 8개)
- **다국어**
  - 헤더 `KO/EN` 토글(같은 글의 다른 언어 URL로 이동, 선택을 `localStorage`에 저장)
  - `detectLang()` (`window.detectLang`) — `?lang=` → `localStorage` → `navigator.languages` 우선순위로 시스템 언어 자동 감지
  - 한국어 기본 URL(`/`, `/posts/...`)은 시스템/저장 언어가 영어면 해당 영어 URL(`/en/`, `/en/posts/...`)로 자동 이동하며, 명시적 `/en/...` URL은 그대로 존중합니다.
- **SEO**
  - 글별 `title`·`description`·`keywords`, canonical, `hreflang`(ko/en/x-default), Open Graph(`article`), Twitter Card(`summary_large_image`)
  - 글별 1200×630 OG 이미지 (`/og/{lang}/{slug}.jpg`, 빌드 시 Pillow로 생성)
  - JSON-LD: 글은 `BlogPosting`, 홈은 `WebSite` + `Organization` + `Blog`
  - `robots.txt`, `sitemap.xml`(hreflang 포함 20 URL), `/rss.xml` autodiscovery
  - 이용약관(`/terms`)·개인정보처리방침(`/privacy`) 페이지 및 전 페이지 푸터 링크
- **디자인**
  - OpenCard 다크 모던 스타일(네이비 그라데이션·글래스 카드·블루/바이올렛 액센트·Pretendard/시스템 폰트)
  - 모바일 390×844 우선 반응형(가로 스크롤 없음, 터치 타깃 34~48px, 가로 스크롤 칩)
  - 외부 스크립트·폰트 CDN·추적 코드 없음(Cloudflare가 자동 삽입하는 Cloudflare Web Analytics 제외)
- **보안·성능**
  - 모든 HTML·피드·이미지·CSS·JS를 하나의 Worker 모듈에 내장 → 엣지에서 즉시 응답(별도 오리진 없음)
  - CSP(`default-src 'self'`, `script-src 'self' https://static.cloudflareinsights.com` 등), HSTS, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, COOP
  - `/healthz` JSON 헬스 체크

## 게시물

| # | slug | 주제 | 날짜 | 분류 |
| --- | --- | --- | --- | --- |
| 1 | `4th-gen-i3-home-server` | 4세대 i3 홈서버로 무료 클라우드 서비스를 만든 이야기 | 2026-12-16 | 인프라 |
| 2 | `solo-developer-cloud-platform` | 1인 개발자가 클라우드 플랫폼을 운영하는 방법 | 2026-12-18 | 개발 |
| 3 | `opencard-one-unified-account` | OpenCard One 통합 계정 개발기 | 2026-12-22 | 제품 |
| 4 | `oracle-cloud-and-home-server` | Oracle Cloud와 홈서버를 결합한 이유 | 2026-12-19 | 인프라 |
| 5 | `why-free-alpine-linux-instances` | 무료 Alpine Linux 인스턴스를 제공하는 이유 | 2026-12-20 | 제품 |
| 6 | `android-openness-campaign` | OpenCard의 안드로이드 개방성 캠페인 | 2026-12-21 | 캠페인 |
| 7 | `opencard-2026-year-in-review` | OpenCard 2026년 개발 결산 (추천 글) | 2026-12-22 | 회고 |
| 8 | `cloud-native-database-overhaul` | 홈서버에서 클라우드 네이티브로: 무중단 DB 이전과 보안 대개편 | 2026-12-23 | 인프라 |
| 9 | `opencard-web-cloud-declaration` | OpenCard Web Cloud 운영 원칙 선언문 | 2026-12-30 | 공지 |

> 공개 글에는 집 IP·내부 호스트명·개인 주소·계정·비밀번호 등 민감 정보를 넣지 않습니다. 함안 홈서버·Oracle Cloud 중계·무료 Alpine 컨테이너·OpenCard One·`keepfree`(OPEN ANDROID) 맥락만 공개 가능한 수준으로 다룹니다.

## 폴더 구성

```
content/
  taxonomy.yml                 카테고리·태그 (KO/EN 라벨, 색상)
  posts/*.yml                  게시물 8편 (YAML frontmatter + KO/EN Markdown 본문)
public/
  styles.css                   다크 모던 디자인 시스템·반응형 (390×844 최적화)
  blog.js                      detectLang(), KO/EN 토글, 검색·필터, TOC·진행률·공유
  terms.html / privacy.html    이용약관·개인정보처리방침 (KO/EN 인라인)
  404.html                     커스텀 404 (KO/EN)
  icon.svg                     파비콘
scripts/
  build.py                     정적 HTML 16쪽·RSS·sitemap·robots·OG 이미지 생성 + Worker 번들
  deploy.py                    Cloudflare Worker 업로드 + DNS AAAA + Worker Route 연결
src/
  worker.js                    라우팅·리다이렉트·보안 헤더·정적 자산 서빙
wrangler.toml                  참고용 Wrangler 설정 (deploy.py가 REST API로 동일하게 프로비저닝)
package.json                   npm run build / deploy
```

## 게시물 추가·수정

`content/taxonomy.yml`에 카테고리·태그를 정의한 뒤 `content/posts/NN-slug.yml`을 추가합니다.

```yaml
slug: my-new-post
date: "2026-12-23T09:00:00+09:00"
category: engineering          # taxonomy.yml의 categories 키
tags: [opencard-web-cloud, linux]
featured: false
accent: violet                 # blue|violet|green|emerald|cyan|amber|rose|indigo
title:
  ko: "제목"
  en: "Title"
summary:
  ko: |
    한 줄 요약
  en: |
    One-line summary
body:
  ko: |
    ## 소제목

    본문 **볼드**, `코드`, [링크](https://example.com), 목록, 표, 인용, 코드 블록 지원
  en: |
    ## Section

    Markdown body...
```

지원 Markdown 하위 집합: `##`/`###`/`####` 제목, 문단, `**볼드**`·`*기울임*`, `` `코드` ``, 링크, `-`/`1.` 목록, `>` 인용, `---`, 파이프 표, 펜스 코드 블록. 목차(TOC)는 `##`/`###`에서 자동 생성됩니다.

## 빌드 · 배포

```bash
# 1) 정적 사이트 생성 (dist/site) + Worker 번들 (dist/worker.js)
python3 scripts/build.py

# 2) Cloudflare 배포 (Worker 업로드 → blog.opencard.uk DNS·Route 연결)
CLOUDFLARE_STATUS_TOKEN="$CLOUDFLARE_STATUS_TOKEN" python3 scripts/deploy.py
```

- 비밀 값은 저장소에 넣지 않습니다. Cloudflare API 토큰은 vault의 `CLOUDFLARE_STATUS_TOKEN`을 사용합니다.
- 의존성: Python 3.12+, `PyYAML`, `Pillow`, OG 이미지용 Noto Sans CJK KR 폰트(`/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf` 또는 시스템 Noto CJK). Worker 배포는 외부 패키지 없이 `urllib`만 사용합니다.
- `deploy.py`는 멱등(idempotent)합니다: 같은 Worker를 덮어쓰고, 이미 있는 DNS AAAA(`blog.opencard.uk → 100::`, proxied)와 Worker Route(`blog.opencard.uk/* → opencard-blog`)는 다시 만들지 않습니다. (Cloudflare Custom Domain API가 이 토큰에서 405를 반환해 status/support/developers와 동일한 `AAAA 100::` + Worker Route 방식을 사용합니다.)

### Cloudflare 리소스

- 계정: `c8d5330266914c4549b5ae3da3c9ecc0`
- Worker: `opencard-blog` (리전: Cloudflare 엣지)
- Zone: `opencard.uk` (`b58b38737d539b37cc30974e150d837d`)
- DNS: `AAAA blog.opencard.uk 100::` (proxied)
- Route: `blog.opencard.uk/*` → `opencard-blog`
- 헬스 체크: `https://blog.opencard.uk/healthz`

## 라우트

| 경로 | 내용 |
| --- | --- |
| `/` · `/en/` | 한국어 / 영어 홈 (히어로·추천 글·검색·필터·글 목록) |
| `/posts/{slug}/` · `/en/posts/{slug}/` | 글 본문 (KO/EN) + TOC·공유·이전/다음 글 |
| `/terms` · `/privacy` | 이용약관 · 개인정보처리방침 (KO/EN, `?lang=en`) |
| `/rss.xml` · `/en/rss.xml` | RSS 2.0 피드 (전체 16개 / 영어 8개) |
| `/sitemap.xml` · `/robots.txt` | SEO |
| `/og/{lang}/{slug}.jpg` · `/og/home-{lang}.jpg` | 1200×630 OG 이미지 |
| `/styles.css` · `/blog.js` · `/icon.svg` | 정적 자산 |
| `/healthz` | JSON 상태 |
| 그 외 | 404 페이지 (`404.html`, 상태 코드 404) |

리다이렉트: `/en → /en/`, `/ko → /`, `/posts → /`, `/posts/{slug} → /posts/{slug}/`, `/feed → /rss.xml`, `/en/feed → /en/rss.xml`, `/terms.html → /terms`, `/favicon.ico → /icon.svg`, `/en/terms → /terms?lang=en`, `/en/privacy → /privacy?lang=en`.

## 검증

`deliverables/opencard-blog/VERIFICATION.md` 및 `scratch/blog-verify/` 참고:

- `verify_http.py`: 라이브 HTTP 273개 체크(전 페이지 200, 메타·JSON-LD, RSS·sitemap XML 파싱, 리다이렉트, 404, 보안 헤더, 민감 정보 미노출).
- `verify_ui.py`: Playwright 라이브 UI 98개 체크(데스크톱 1440×900 · 모바일 390×844, 검색·필터·TOC·읽기 시간·공유·링크 복사, KO/EN 토글, `detectLang()` 자동 감지, 콘솔 오류 0, 가로 오버플로 0).
- 스크린샷: `deliverables/opencard-blog/` (데스크톱·모바일·KO/EN·홈·글·약관·404·필터링·검색 상태).

## 라이선스

MIT © 2026 OpenCard
