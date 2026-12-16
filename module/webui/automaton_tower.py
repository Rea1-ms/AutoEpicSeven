"""Tower profile controls contributed through the existing task-detail hook."""

from dataclasses import replace

from pywebio.input import file_upload
from pywebio.output import (
    clear,
    close_popup,
    popup,
    put_buttons,
    put_file,
    put_html,
    put_scope,
    put_text,
    put_warning,
    use_scope,
)
from pywebio.pin import pin, pin_on_change, put_textarea
from pywebio.session import run_js

from module.logger import logger
from module.webui.lang import t
from module.webui.pin import put_checkbox, put_input, put_select
from module.webui.utils import toast
from tasks.automaton_tower.policy import MAX_PROFILE_BYTES, ProfileError
from tasks.automaton_tower.profile_store import (
    DIFFICULTIES,
    ProfileStore,
    StaminaSettings,
)

SCOPE = "automaton-tower-settings"
SELECT = "automaton_tower_profile_choice"
EDITOR = "automaton_tower_profile_editor"
DEBUG = "automaton_tower_debug_capture"
REFILL = "automaton_tower_stamina_refill"
RESERVE = "automaton_tower_stamina_reserve"
RESERVE_SCOPE = "automaton-tower-stamina-reserve"
DIFFICULTY = "automaton_tower_difficulty"
LEGACY = "legacy"


def render_automaton_tower_panel(gui):
    put_scope(SCOPE, scope="groups")
    render_profile_controls(gui)


def _put_setting(kind, name, title, control, help_text, *, scope=None):
    put_scope(
        f"arg_container-{kind}-{name}",
        [
            put_scope(f"{name}-description", [
                put_text(title).style("--arg-title--"),
                put_text(help_text).style("--arg-help--"),
            ]),
            control,
        ],
        scope=scope,
    )


def _put_toggle(name, title, enabled, help_text):
    _put_setting(
        "checkbox", name, title,
        put_checkbox(
            name, options=[{"label": "", "value": "enabled"}],
            value=["enabled"] if enabled else [],
        ).style("text-align: center"),
        help_text,
    )
    run_js('document.getElementsByName(name)[0]?.setAttribute("aria-label", title)',
           name=name, title=title)


def render_profile_controls(gui, *, selected=None):
    store = ProfileStore()
    account = gui.alas_name

    def report_error(exc):
        logger.warning(f"Automaton Tower panel: {exc}")
        toast(t("Gui.AutomatonTower.ActionFailed"), color="error", duration=6)

    def show_read_error(exc):
        logger.warning(f"Automaton Tower panel read failed: {exc}")
        put_warning(t("Gui.AutomatonTower.SettingsReadFailed"))

    def selected_id():
        value = pin[SELECT]
        if not value:
            raise ProfileError(t("Gui.AutomatonTower.ExportNeedsProfile"))
        return None if value == LEGACY else value

    def save_debug(value):
        try:
            store.set_debug_enabled(account, "enabled" in (value or []))
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return
        toast(t("Gui.AutomatonTower.DebugSaved"), duration=1, color="success")

    def save_difficulty(value):
        try:
            store.set_difficulty(account, value)
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return
        toast(t("Gui.AutomatonTower.DifficultySaved"), duration=1, color="success")

    def save_stamina(**changes) -> StaminaSettings | None:
        try:
            settings = replace(store.stamina(account), **changes)
            store.set_stamina(account, settings)
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return None
        if "enabled" in changes:
            toast(t("Gui.AutomatonTower.StaminaSaved"), duration=1, color="success")
        return settings

    def save_refill(value):
        settings = save_stamina(enabled="enabled" in (value or []))
        if settings is not None:
            render_reserve(settings)

    def save_reserve(value):
        if value is not None:
            save_stamina(reserve_leaves=value)

    def render_reserve(settings: StaminaSettings):
        clear(RESERVE_SCOPE)
        if not settings.enabled:
            return
        title = t("Gui.AutomatonTower.ReserveTitle")
        _put_setting(
            "input", RESERVE, title,
            put_input(
                RESERVE, type="number", value=settings.reserve_leaves,
                min=0, step=1, **{"aria-label": title},
            ).style("--input--"),
            t("Gui.AutomatonTower.ReserveHelp"),
            scope=RESERVE_SCOPE,
        )
        pin_on_change(RESERVE, save_reserve, clear=True, serial_mode=True)

    def activate():
        try:
            store.activate(account, selected_id())
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return
        toast(t("Gui.AutomatonTower.ProfileSaved"))
        render_profile_controls(gui)

    def import_file():
        upload = file_upload(
            t("Gui.AutomatonTower.ImportFileLabel"),
            accept=".yaml,.yml",
            max_size=MAX_PROFILE_BYTES,
            required=False,
        )
        if upload is None:
            return
        try:
            profile_id = store.import_profile(upload["content"])
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return
        render_profile_controls(gui, selected=profile_id)

    def export_file():
        profile_id = selected_id()
        if profile_id is None:
            toast(
                t("Gui.AutomatonTower.ExportNeedsProfile"),
                color="error",
                duration=4,
            )
            return
        try:
            content = store.export(profile_id)
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return
        with popup(t("Gui.AutomatonTower.ExportPopupTitle")):
            put_file(
                t("Gui.AutomatonTower.ExportFilename"),
                content,
                label=t("Gui.AutomatonTower.ProfileDownload"),
            )

    def edit_copy():
        try:
            content = store.export(selected_id() or "builtin:thief_back").decode(
                "utf-8-sig"
            )
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return

        def save_copy():
            try:
                profile_id = store.import_profile(pin[EDITOR])
            except (ProfileError, OSError) as exc:
                report_error(exc)
                return
            close_popup()
            render_profile_controls(gui, selected=profile_id)

        with popup(t("Gui.AutomatonTower.EditPopupTitle"), size="large"):
            put_text(t("Gui.AutomatonTower.EditHelp"))
            put_textarea(EDITOR, value=content, rows=20)
            put_buttons(
                [t("Gui.AutomatonTower.SaveCopy"), t("Gui.AutomatonTower.Cancel")],
                onclick=[save_copy, close_popup],
            )

    with use_scope(SCOPE, clear=True):
        difficulty = "current"
        try:
            difficulty = store.difficulty(account)
        except (ProfileError, OSError) as exc:
            show_read_error(exc)
        title = t("Gui.AutomatonTower.DifficultyTitle")
        labels = (
            t("Gui.AutomatonTower.DifficultyCurrent"),
            t("Gui.AutomatonTower.DifficultyHighest"),
            *(
                t("Gui.AutomatonTower.DifficultyStage", stage=stage)
                for stage in range(1, 6)
            ),
        )
        _put_setting(
            "select", DIFFICULTY, title,
            put_select(
                DIFFICULTY,
                options=[{"label": label, "value": stage} for label, stage in zip(labels, DIFFICULTIES)],
                value=difficulty, **{"aria-label": title},
            ).style("--input--"),
            t("Gui.AutomatonTower.DifficultyHelp"),
        )
        pin_on_change(DIFFICULTY, save_difficulty, clear=True, serial_mode=True)

        with use_scope("group_automaton_tower_profile"):
            put_text(t("Gui.AutomatonTower.ProfileTitle"))
            put_text(t("Gui.AutomatonTower.ProfileHelp"))
            put_html('<hr class="hr-group">')
            profiles = store.list_profiles()
            active = None
            active_read_error = False
            try:
                active = store.active_id(account)
                if active is not None:
                    store.load(active)
            except (ProfileError, OSError) as exc:
                show_read_error(exc)
                active_read_error = True
            labels = {LEGACY: t("Gui.AutomatonTower.ProfileLegacy")}
            for profile in profiles:
                prefix = (
                    t("Gui.AutomatonTower.ProfileBuiltinPrefix")
                    if profile.builtin
                    else t("Gui.AutomatonTower.ProfileUserPrefix")
                )
                label = prefix + profile.name
                if profile.error:
                    logger.warning(
                        f"Automaton Tower profile {profile.name}: {profile.error}"
                    )
                    put_warning(
                        t("Gui.AutomatonTower.InvalidProfileWarning", name=profile.name)
                    )
                    label = t("Gui.AutomatonTower.ProfileInvalidPrefix") + profile.name
                if not profile.builtin:
                    label += " · " + profile.id.split(":", 1)[1][:6]
                labels[profile.id] = label
            active_value = active or LEGACY
            labels.setdefault(
                active_value, t("Gui.AutomatonTower.ProfileUnreadable")
            )
            current_label = (
                t("Gui.AutomatonTower.ProfileUnreadable")
                if active_read_error
                else labels[active_value]
            )
            select_title = t("Gui.AutomatonTower.ProfileSelectTitle")
            _put_setting(
                "select", SELECT, select_title,
                put_select(
                    SELECT,
                    options=[
                        {"label": label, "value": key}
                        for key, label in labels.items()
                    ],
                    value=selected if selected in labels else active_value,
                    **{"aria-label": select_title},
                ).style("--input--"),
                t("Gui.AutomatonTower.ProfileSelectHelp", current=current_label),
            )
            put_buttons(
                [
                    {"label": t("Gui.AutomatonTower.ProfileActivate"), "value": "activate", "color": "on"},
                    {"label": t("Gui.AutomatonTower.ProfileImport"), "value": "import", "color": "off"},
                    {"label": t("Gui.AutomatonTower.ProfileExport"), "value": "export", "color": "off"},
                    {"label": t("Gui.AutomatonTower.ProfileEditCopy"), "value": "edit", "color": "off"},
                ],
                onclick=[activate, import_file, export_file, edit_copy], small=True,
            ).style("margin-top: .375rem")

        with use_scope("group_automaton_tower_stamina"):
            put_text(t("Gui.AutomatonTower.StaminaTitle"))
            put_text(t("Gui.AutomatonTower.StaminaHelp"))
            put_html('<hr class="hr-group">')
            stamina = StaminaSettings()
            try:
                stamina = store.stamina(account)
            except (ProfileError, OSError) as exc:
                show_read_error(exc)
            _put_toggle(
                REFILL,
                t("Gui.AutomatonTower.RefillTitle"),
                stamina.enabled,
                t("Gui.AutomatonTower.RefillHelp"),
            )
            put_scope(RESERVE_SCOPE)
            render_reserve(stamina)
            pin_on_change(REFILL, save_refill, clear=True, serial_mode=True)

        with use_scope("group_automaton_tower_debug"):
            put_text(t("Gui.AutomatonTower.DebugTitle"))
            put_text(t("Gui.AutomatonTower.DebugHelp", count=len(store.catalog.by_id)))
            put_html('<hr class="hr-group">')
            enabled = False
            try:
                enabled = store.debug_enabled(account)
            except (ProfileError, OSError) as exc:
                show_read_error(exc)
            _put_toggle(
                DEBUG,
                t("Gui.AutomatonTower.DebugToggleTitle"),
                enabled,
                t("Gui.AutomatonTower.DebugToggleHelp"),
            )
            pin_on_change(DEBUG, save_debug, clear=True, serial_mode=True)
