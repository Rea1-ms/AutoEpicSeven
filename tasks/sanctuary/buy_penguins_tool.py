from module.config.config import AzurLaneConfig
from module.session import run_with_session_recovery


def run_tool(config_name: str) -> int | bool:
    """Run a single manual purchase session, after selecting the device server."""
    config = AzurLaneConfig(config_name, task='BuyPenguins')
    from module.device.device import Device
    device = Device(config=config)
    from tasks.sanctuary.buy_penguins import BuyPenguins
    task = BuyPenguins(config=config, device=device)
    return run_with_session_recovery(task, 'BuyPenguins', task.run)
