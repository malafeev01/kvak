"""Scrapers for companies' own career pages (ats_type='custom', board_token=<site key>)."""
from .albourne import AlbourneSite
from .amdocs import AmdocsCyprusSite
from .axlebolt import AxleboltSite
from .base import SiteScraper
from .bolt import BoltSite
from .eurobank import EurobankCyprusSite
from .fanzino import FanzinoSite
from .funcorp import FunCorpSite
from .fxbo import FxboSite
from .g5 import G5Site
from .mygames import MyGamesSite
from .nekki import NekkiSite
from .nexters import NextersSite
from .playrix import PlayrixSite
from .spotware import SpotwareSite
from .wisebits import WisebitsSite

SITES: dict[str, SiteScraper] = {s.key: s for s in (
    BoltSite(), PlayrixSite(), NextersSite(), WisebitsSite(), SpotwareSite(), FxboSite(), G5Site(),
    AmdocsCyprusSite(), FanzinoSite(), AlbourneSite(), NekkiSite(), MyGamesSite(), FunCorpSite(), AxleboltSite(),
    EurobankCyprusSite())}
