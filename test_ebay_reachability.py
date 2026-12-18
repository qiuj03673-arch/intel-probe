# -*- coding: utf-8 -*-
"""
GitHub Actions 可达性实测（零成本方案验证）
目的：验证 GitHub 云端 IP（数据中心）能否合法访问 eBay 公开页面。
纪律：只做只读 GET，不带任何绕过验证码/反自动化的手段；被拦截就如实记 BLOCKED。
输出：Markdown 摘要（写入 $GITHUB_STEP_SUMMARY）+ results.json artifact。
"""
import json
import time
import datetime
import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# 探针清单：目标页 + 判定可达时应出现的页面特征（不猜，按特征判定）
PROBES = [
    {
        "name": "eBay 商品页（目标竞品 283076331011）",
        "url": "https://www.ebay.com/itm/283076331011",
        "expect": "C-HORSE",
        "platform": "eBay",
    },
    {
        "name": "eBay 商品页（用户参考品 297947134649）",
        "url": "https://www.ebay.com/itm/297947134649",
        "expect": "ebay",
        "platform": "eBay",
    },
    {
        "name": "eBay 搜索结果页",
        "url": "https://www.ebay.com/sch/i.html?_nkw=1%2F2+oz+adhesive+stick+on+wheel+weights",
        "expect": "srp-results",
        "platform": "eBay",
    },
    {
        "name": "eBay 已售页（sold listings）",
        "url": "https://www.ebay.com/sch/i.html?_nkw=adhesive+wheel+weights+1%2F2+oz&LH_Sold=1&LH_Complete=1",
        "expect": "srp-results",
        "platform": "eBay",
    },
    {
        "name": "Amazon 商品页（B0D2L1GTFW，次要探针）",
        "url": "https://www.amazon.com/dp/B0D2L1GTFW",
        "expect": "dp",
        "platform": "Amazon",
    },
    {
        "name": "备源：DuckDuckGo HTML 搜索",
        "url": "https://html.duckduckgo.com/html/?q=1%2F2+oz+adhesive+stick+on+wheel+weights+ebay",
        "expect": "result",
        "platform": "FALLBACK",
    },
    {
        "name": "备源：Bing 搜索",
        "url": "https://www.bing.com/search?q=1%2F2+oz+adhesive+stick+on+wheel+weights+ebay",
        "expect": "b_results",
        "platform": "FALLBACK",
    },
]

# 与 degradation_executor 的 FAILURE_TYPES 对齐的判定口径
BLOCK_MARKERS = ["captcha", "are you a human", "pardon our interruption", "unusual traffic",
                 "access denied", "blocked", "press & hold", "robot check"]


def probe(item):
    row = {"name": item["name"], "url": item["url"], "platform": item["platform"]}
    t0 = time.time()
    try:
        r = requests.get(item["url"], headers=HEADERS, timeout=20, allow_redirects=True)
        body_head = r.text[:4000].lower()
        row["http_status"] = r.status_code
        row["latency_s"] = round(time.time() - t0, 2)
        row["final_url"] = r.url
        row["bytes"] = len(r.text)
        if r.status_code == 200:
            hit = any(m in body_head for m in BLOCK_MARKERS)
            expect_hit = item["expect"].lower() in r.text[:60000].lower()
            if hit:
                row["verdict"] = "BOT_BLOCKED"     # 200 但页面是拦截页
            elif expect_hit:
                row["verdict"] = "REACHABLE"       # 真实内容页
            else:
                row["verdict"] = "UNKNOWN_PAGE"    # 200 但特征不符，需要人工看
        else:
            row["verdict"] = "HTTP_%d" % r.status_code
        row["note"] = r.text[:120].replace("\n", " ") if r.status_code != 200 else ""
    except requests.exceptions.Timeout:
        row.update({"verdict": "TIMEOUT", "latency_s": round(time.time() - t0, 2), "http_status": None})
    except requests.exceptions.ConnectionError as e:
        row.update({"verdict": "CONNECTION_ERROR", "http_status": None,
                    "note": str(e)[:150]})
    except Exception as e:  # 未分类：按降级纪律记录，不猜
        row.update({"verdict": "UNCLASSIFIED", "http_status": None, "note": str(e)[:150]})
    return row


def verdict_badge(v):
    if v == "REACHABLE":
        return "OK"
    if v in ("BOT_BLOCKED",) or v.startswith("HTTP_403") or v.startswith("HTTP_429"):
        return "BLOCKED"
    if v in ("TIMEOUT", "CONNECTION_ERROR"):
        return "FAIL"
    return "UNKNOWN"


def main():
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    results = [probe(p) for p in PROBES]
    out = {"run_at": ts, "runner_ip_class": "GitHub-hosted (datacenter)", "results": results}

    lines = ["## eBay/备源可达性实测（GitHub Actions 免费通道）",
             "",
             "运行时间：%s" % ts, "",
             "| 探针 | 平台 | 结果 | HTTP | 耗时s | 判定口径 |",
             "|---|---|---|---|---|---|"]
    for r in results:
        lines.append("| %s | %s | `%s` | %s | %s | %s |" % (
            r["name"], r["platform"], r["verdict"],
            r.get("http_status") or "-", r.get("latency_s") or "-",
            verdict_badge(r["verdict"])))
    reachable = [r for r in results if r["verdict"] == "REACHABLE"]
    blocked = [r for r in results if verdict_badge(r["verdict"]) == "BLOCKED"]
    lines += ["", "**结论（自动生成，如实记录）**：",
              "- REACHABLE：%d/%d（直连+备源合计）" % (len(reachable), len(results)),
              "- BLOCKED：%d —— 数据中心 IP 被反自动化拦截" % len(blocked),
              "- BLOCKED 时按降级纪律执行：不绕过，切换搜索快照备源；备源也失败则记 U 级未知。",
              "- 本测试只做只读 GET，未使用任何验证码/反自动化绕过手段。"]

    report = "\n".join(lines)
    print(report)
    with open("results.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
