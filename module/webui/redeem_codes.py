from pywebio.output import put_table, put_text, put_warning

from module.game_info.redeem_codes import RedeemCode
from module.webui.lang import t

REDEEM_CODES_PAGE = "RedeemCodes"
REDEEM_COUPON_URL = "https://epic7.onstove.com/en/coupon"


def put_redeem_code_list(codes: tuple[RedeemCode, ...] | None) -> None:
    if codes is None:
        put_warning(t("Gui.RedeemCodes.Unavailable"))
    elif not codes:
        put_text(t("Gui.RedeemCodes.Empty"))
    else:
        put_table(
            [
                [
                    put_text(row.code).style("font-family: monospace; user-select: all; overflow-wrap: anywhere"),
                    t(f"Gui.RedeemCodes.{row.server}"),
                    row.expires_at.strftime("%Y-%m-%d %H:%M:%S"),
                ]
                for row in codes
            ],
            header=[
                t("Gui.MenuDevelop.RedeemCodes"),
                t("Gui.RedeemCodes.Server"),
                t("Gui.RedeemCodes.Expires"),
            ],
        )
