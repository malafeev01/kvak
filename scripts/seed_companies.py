"""Insert example companies (idempotent).

Source: research of Cyprus IT companies; the list mirrors the companies table of the running
instance, so every token was confirmed by a successful scan.

    docker compose run --rm api python scripts/seed_companies.py
"""
import argparse
import asyncio

import asyncpg

from kvak_common.config import get_settings

# name, ats_type, ats_region, board_token, domain, city, careers_url
# Mirrors the production companies table (all verified against the live boards).
COMPANIES = [
    ("Wargaming",                  "greenhouse",      "global", "wargamingen",           "gamedev",      "Nicosia",  "https://job-boards.greenhouse.io/wargamingen"),
    ("Exness",                     "greenhouse",      "global", "exnessgloballimited",   "fintech",      "Limassol", "https://job-boards.eu.greenhouse.io/exnessgloballimited"),
    ("JetBrains",                  "greenhouse",      "global", "jetbrains",             "devtools",     "Limassol", "https://job-boards.greenhouse.io/jetbrains"),
    ("XM",                         "lever",           "eu",     "xm",                    "fintech",      "Limassol", "https://jobs.eu.lever.co/xm"),
    ("KTO",                        "lever",           "eu",     "kto",                   "igaming",      "Limassol", "https://jobs.eu.lever.co/kto"),
    ("Capital.com",                "lever",           "global", "capital",               "fintech",      "Limassol", "https://jobs.lever.co/capital"),
    ("Volka Games",                "teamtailor",      "global", "volka",                 "gamedev",      "Limassol", "https://volka.teamtailor.com/jobs"),
    ("Canonical",                  "greenhouse",      "global", "canonical",             "software",     "Nicosia",  "https://boards.greenhouse.io/canonical"),
    ("Kraken",                     "ashby",           "global", "kraken.com",            "crypto",       "Cyprus",   "https://jobs.ashbyhq.com/kraken.com"),
    ("Payward (Kraken group)",     "ashby",           "global", "Payward",               "crypto",       None,       "https://jobs.ashbyhq.com/Payward"),
    ("Fayara",                     "ashby",           "global", "fayaracareers",         "outsource",    "Limassol", "https://jobs.ashbyhq.com/fayaracareers"),
    ("Etoro",                      "greenhouse",      "global", "etoroltd",              "fintech",      None,       "https://www.etoro.com/about/careers/"),
    ("BrainRocket",                "greenhouse",      "global", "brainrocketltd",        "igaming",      None,       "https://job-boards.eu.greenhouse.io/brainrocketltd"),
    ("TradingView",                "teamtailor",      "global", "tradingview",           "Fintech",      "Limassol", "https://www.tradingview.com/careers/"),
    ("Mayflower",                  "recruitee",       "global", "mayflower",             "IT outsource", None,       "https://mayflower.work/vacancies"),
    ("Aloplay",                    "bamboohr",        "global", "aloplay",               "IGaming",      None,       "https://aloplay.com/careers/"),
    ("ZeptoLab",                   "workable",        "global", "zeptolab",              "GameDev",      None,       "https://apply.workable.com/zeptolab/"),
    ("Kpler",                      "lever",           "global", "kpler",                 "IT outsource", None,       "https://jobs.lever.co/kpler?location=Cyprus"),
    ("Scorewarrior",               "ashby",           "global", "scorewarrior",          "GameDev",      None,       "https://jobs.ashbyhq.com/scorewarrior/"),
    ("Paybl",                      "workable",        "global", "payabl",                "Fintech",      None,       "https://apply.workable.com/payabl/"),
    ("MUFG",                       "smartrecruiters", "global", "MUFGInvestorServices",  "Fintech",      None,       "https://careers.smartrecruiters.com/MUFGInvestorServices"),
    ("Libertex Europe",            "workable",        "global", "libertexgroup",         "Fintech",      None,       "https://apply.workable.com/libertexgroup/"),
    ("Pepperstone",                "workable",        "global", "pepperstone",           "Fintech",      None,       "https://apply.workable.com/pepperstone/"),
    ("Brainforce",                 "workable",        "global", "brainforce",            "IT outsource", None,       "https://apply.workable.com/brainforce/"),
    ("Outfit7",                    "greenhouse",      "global", "outfit7",               "GameDev",      None,       "https://job-boards.greenhouse.io/outfit7"),
    ("Belka Games",                "greenhouse",      "global", "tripledotstudios",      "GameDev",      None,       "https://job-boards.eu.greenhouse.io/tripledotstudios"),
    ("Playtech Services (Cyprus)", "smartrecruiters", "global", "Playtech",              "IGaming",      None,       "https://careers.smartrecruiters.com/Playtech"),
    ("Workato",                    "greenhouse",      "global", "workato",               "Product",      None,       "https://job-boards.greenhouse.io/workato"),
    ("Quadcode",                   "lever",           "eu",     "quadcode",              "Product",      None,       "https://jobs.eu.lever.co/quadcode"),
    ("FxPro",                      "greenhouse",      "global", "fxpro",                 "Fintech",      None,       "https://job-boards.eu.greenhouse.io/fxpro"),
    ("FP Markets",                 "workable",        "global", "fpmarkets",             "Fintech",      None,       "https://apply.workable.com/fpmarkets/"),
    ("Azul (Zulu OpenJDK)",        "lever",           "global", "azul",                  "Product",      None,       "https://jobs.lever.co/azul"),
    ("Zeal Holdings",              "workable",        "global", "zealgroup",             "Fintech",      None,       "https://apply.workable.com/zealgroup/"),
    ("Easybrain",                  "lever",           "global", "easybrain",             "gamedev",      "Limassol", "https://jobs.lever.co/easybrain"),
    ("Kairostek",                  "teamtailor",      "global", "career.kairostek.ai",   None,           "Limassol", "https://career.kairostek.ai/jobs"),
    ("Xenithpay",                  "teamtailor",      "global", "careers.xenithpay.com", "fintech",      None,       "https://careers.xenithpay.com/jobs"),
    ("Soft2Bet",                   "greenhouse",      "global", "soft2bet",              "igaming",      "Limassol", "https://job-boards.greenhouse.io/soft2bet"),
    ("Sumsub",                     "teamtailor",      "global", "careers.sumsub.com",    "fintech",      "Limassol", "https://careers.sumsub.com/jobs"),
    ("JustMarkets",                "greenhouse",      "global", "justmarkets",           "fintech",      "Limassol", "https://job-boards.greenhouse.io/justmarkets"),
    ("Exante",                     "greenhouse",      "global", "xntltd",                "fintech",      "Limassol", "https://job-boards.eu.greenhouse.io/xntltd"),
    ("Tototheo",                   "bamboohr",        "global", "tototheo",              "maritime-tech", "Limassol", "https://tototheo.bamboohr.com/careers/"),
    # Comeet: board_token = "<company uid>_<token>" (both public, embedded in the company's career page)
    ("MEDvidi",                    "comeet",          "global", "2A.003_A2346F51E6946F55B3B511832AFA23288CA23", "healthtech", None, "https://medvidi.com/careers/"),
    ("Plus500",                    "comeet",          "global", "A1.00F_1AF6BCA1AF27A1A35E86B6BC50D0", "fintech", "Limassol", "https://careers.plus500.com/"),
    ("inDrive",                    "pinpoint",        "global", "indrive",               "mobility",     "Limassol", "https://indrive.pinpointhq.com/"),
    ("Wheely",                     "greenhouse",      "global", "wheely",                "mobility",     "Nicosia",  "https://job-boards.greenhouse.io/wheely"),
    ("IC Markets",                 "bamboohr",        "global", "icmarkets",             "fintech",      "Limassol", "https://icmarkets.bamboohr.com/careers"),
    ("Tether",                     "recruitee",       "global", "tether",                "crypto",       None,       "https://tether.recruitee.com/"),
    ("Zexter",                     "teamtailor",      "global", "careers.zexter.com",    "igaming",      "Limassol", "https://careers.zexter.com/"),
    ("Nexcess (Servers.com)",      "rippling",        "global", "nexcess",               "hosting",      "Limassol", "https://ats.rippling.com/nexcess/jobs"),
    ("Plata",                      "greenhouse",      "global", "platacard",             "fintech",      "Limassol", "https://plata.careers/vacancy"),
    # from the wantapply.com Cyprus list (2026-12-04); city only where the board itself shows a Cyprus office
    ("SOFTSWISS",                  "teamtailor",      "global", "softswiss",             "igaming",      None,       "https://softswiss.teamtailor.com/jobs"),
    ("CoinsPaid",                  "lever",           "global", "coinspaid",             "crypto",       None,       "https://jobs.lever.co/coinspaid"),
    ("Nebius",                     "greenhouse",      "global", "nebius",                "ai-cloud",     None,       "https://job-boards.greenhouse.io/nebius"),
    ("GoMining",                   "workable",        "global", "gomining",              "crypto",       None,       "https://apply.workable.com/gomining/"),
    ("Constructor",                "ashby",           "global", "constructor",           "software",     None,       "https://jobs.ashbyhq.com/constructor"),
    ("Eqvilent",                   "bamboohr",        "global", "eqvilent",              "fintech",      None,       "https://eqvilent.bamboohr.com/careers"),
    ("Unlimit",                    "lever",           "global", "unlimit",               "fintech",      None,       "https://jobs.lever.co/unlimit"),
    ("Xsolla",                     "lever",           "global", "xsolla",                "gamedev",      None,       "https://jobs.lever.co/xsolla"),
    ("HyperHug",                   "ashby",           "global", "hyperhug",              "gamedev",      "Limassol", "https://jobs.ashbyhq.com/hyperhug"),
    ("Ruby Labs",                  "ashby",           "global", "ruby-labs",             "software",     None,       "https://jobs.ashbyhq.com/ruby-labs"),
    ("Social Discovery Group",     "teamtailor",      "global", "sdg",                   "software",     "Paphos",   "https://sdg.teamtailor.com/jobs"),
    ("X-FLOW",                     "bamboohr",        "global", "xflow",                 "gamedev",      "Limassol", "https://xflow.bamboohr.com/careers"),
    ("PrimeXBT",                   "greenhouse",      "global", "primexbt",              "crypto",       None,       "https://job-boards.greenhouse.io/primexbt"),
    ("Freedom24 (Freedom Finance Europe)", "workable", "global", "freedomfinanceeu",      "fintech",      None,       "https://apply.workable.com/freedomfinanceeu/"),
    ("AB Games",                   "workable",        "global", "ab-games",              "gamedev",      "Limassol", "https://apply.workable.com/ab-games/"),
    ("StellarTech",                "bamboohr",        "global", "stellartech",           "software",     "Limassol", "https://stellartech.bamboohr.com/careers"),
    ("Formula",                    "ashby",           "global", "formula",               "healthtech",   None,       "https://jobs.ashbyhq.com/formula"),
    ("Altery",                     "hibob",           "global", "altery",                "fintech",      "Limassol", "https://altery.careers.hibob.com/"),
    ("Gepard Media",               "teamtailor",      "global", "careers.gepardmedia.ee", "igaming",     "Limassol", "https://careers.gepardmedia.ee/jobs"),
    ("TechBiz Global",             "recruitee",       "global", "jobs.techbiz.global",   "recruitment",  None,       "https://jobs.techbiz.global/?jobs-c88dea0d%5Bcountry%5D%5B%5D=CY"),
    ("Point Nine (P9DT)",          "zohorecruit",     "eu",     "p9dt",                  "regtech",      "Nicosia",  "https://www.p9dt.com/careers/"),
    # own career pages (ats_type=custom, board_token = scraper key in scan_worker/adapters/sites):
    ("Playrix",                    "custom", "global", "playrix",       "gamedev",  "Limassol", "https://playrix.com/job/open"),
    ("Nexters (GDEV)",             "custom", "global", "nexters",       "gamedev",  "Limassol", "https://www.nexters.com/careers/"),
    ("WiseBits",                   "custom", "global", "wisebits",      "software", "Limassol", "https://wisebits.com/#positions"),
    ("Spotware Systems (cTrader)", "custom", "global", "spotware",      "fintech",  "Limassol", "https://careers.spotware.com/jobs"),
    ("FXBO",                       "custom", "global", "fxbo",          "fintech",  "Limassol", "https://careers.fxbo.com/careers"),
    ("G5 Games",                   "custom", "global", "g5",            "gamedev",  "Limassol", "https://jobs.g5.com/cyprus"),
    ("Amdocs",                     "custom", "global", "amdocs-cyprus", "software", "Limassol", "https://jobs.amdocs.com/careers?location=Cyprus"),
    ("Bolt",                       "custom", "global", "bolt",          "mobility", None,       "https://bolt.eu/en/careers/positions/"),
    ("Fanzino",                    "custom", "global", "fanzino",       "gamedev",  "Limassol", "https://fanzino.com/careers"),
    ("Albourne Partners",          "custom", "global", "albourne",      "fintech",  "Nicosia",  "https://www-eu.albourne.com/albourne/workwithus"),
    ("Nekki",                      "custom", "global", "nekki",         "gamedev",  "Limassol", "https://nekki.com/#vacancies"),
    ("MY.GAMES",                   "custom", "global", "mygames",       "gamedev",  "Limassol", "https://careers.my.games/all"),
    ("FunCorp (iFunny)",           "custom", "global", "funcorp",       "software", "Limassol", "https://funcorp.dev/#vacancies"),
    ("Axlebolt (Standoff 2)",      "custom", "global", "axlebolt",      "gamedev",  "Limassol", "https://axlebolt.com/vacancies/"),
    ("Eurobank Cyprus",            "custom", "global", "eurobank-cyprus", "banking", "Nicosia", "https://www.eurobank.cy/en/group/open-vacancies/"),
    # not added: CFI (cfi.trade answers with a Cloudflare JS challenge), Mitrade (no own job list: LinkedIn/Seek only),
    # 3CX (Odoo job page at ops.3cx.com/jobs, empty at the moment: no markup to write a scraper against)
    # NCR Atleos and FIS (Workday: the jobs API answers with a Cloudflare JS challenge), HFM and B2Tech (Cloudflare
    # challenge on the career site), NetU (403 for non-browser clients), Deloitte Cyprus (cydeloittecareers.com has an
    # expired TLS certificate), Revolut (Cloudflare challenge), Equiti (SAP SuccessFactors career portal: no
    # adapter yet), EPAM (robots.txt disallows /api, the only source of the job list by country), Playkot
    # (playkot.com/jobs shows no open jobs at the moment: no markup to write a scraper against)
]

# Small public boards (not Cyprus) to try each adapter on real data:  python scripts/seed_companies.py --smoke
SMOKE = [
    ("[smoke] Hugging Face", "workable",   "global", "huggingface", None, None, "https://apply.workable.com/huggingface/"),
    ("[smoke] bunq",         "recruitee",  "global", "bunq",        None, None, "https://careers.bunq.com/"),
    ("[smoke] Proxima",      "teamtailor", "global", "proxima",     None, None, "https://proxima.teamtailor.com/jobs"),
]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="add small public boards to test the adapters")
    companies = COMPANIES + (SMOKE if parser.parse_args().smoke else [])
    conn = await asyncpg.connect(get_settings().database_url)
    try:
        inserted = 0
        for name, ats, region, token, domain, city, url in companies:
            status = await conn.execute(
                """INSERT INTO companies (name, ats_type, ats_region, board_token, domain, city, careers_url)
                   VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT (ats_type, ats_region, board_token) DO NOTHING""",
                name, ats, region, token, domain, city, url)
            inserted += status.endswith("1")
        print(f"inserted {inserted} new companies, {len(companies) - inserted} already existed")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
