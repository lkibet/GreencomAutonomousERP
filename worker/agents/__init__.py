"""Register future module agents here. FastAPI routes are independent of the registry."""

from .base_agent import BaseModuleAgent
from .inventory_agent import InventoryModuleAgent
from .procurement_agent import ProcurementModuleAgent
from .finance_agent import FinanceModuleAgent
from .sales_agent import SalesModuleAgent
from .service_agent import ServiceModuleAgent
from .cfo_agent import ExecutiveCFOAgent

# Register classes by BC module name. Construct one per job so mutable state is isolated.
AGENTS: dict[str, type[BaseModuleAgent]] = {
    SalesModuleAgent.module_name: SalesModuleAgent,
    InventoryModuleAgent.module_name: InventoryModuleAgent,
    ProcurementModuleAgent.module_name: ProcurementModuleAgent,
    FinanceModuleAgent.module_name: FinanceModuleAgent,
    ServiceModuleAgent.module_name: ServiceModuleAgent,
    ExecutiveCFOAgent.module_name: ExecutiveCFOAgent,
}
