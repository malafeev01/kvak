from .ashby import AshbyAdapter
from .bamboohr import BambooHRAdapter
from .base import BaseAdapter, PermanentAdapterError
from .comeet import ComeetAdapter
from .custom import CustomSiteAdapter
from .greenhouse import GreenhouseAdapter
from .hibob import HiBobAdapter
from .lever import LeverAdapter
from .pinpoint import PinpointAdapter
from .recruitee import RecruiteeAdapter
from .rippling import RipplingAdapter
from .smartrecruiters import SmartRecruitersAdapter
from .teamtailor import TeamtailorAdapter
from .workable import WorkableAdapter
from .zohorecruit import ZohoRecruitAdapter

ADAPTERS: dict[str, BaseAdapter] = {a.ats_type: a for a in (
    GreenhouseAdapter(), LeverAdapter(), AshbyAdapter(), WorkableAdapter(), RecruiteeAdapter(),
    TeamtailorAdapter(), BambooHRAdapter(), SmartRecruitersAdapter(), ComeetAdapter(), PinpointAdapter(), RipplingAdapter(),
    HiBobAdapter(), ZohoRecruitAdapter(), CustomSiteAdapter())}


def get_adapter(ats_type: str) -> BaseAdapter:
    try:
        return ADAPTERS[ats_type]
    except KeyError:
        raise PermanentAdapterError(f"no adapter for ats_type={ats_type!r}") from None
