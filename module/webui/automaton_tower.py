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
        toast(str(exc), color="error", duration=6)

    def selected_id():
        value = pin[SELECT]
        if not value:
            raise ProfileError("请先选择方案")
        return None if value == LEGACY else value

    def save_debug(value):
        try:
            store.set_debug_enabled(account, "enabled" in (value or []))
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return
        toast("调试设置已保存。", duration=1, color="success")

    def save_difficulty(value):
        try:
            store.set_difficulty(account, value)
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return
        toast("难度已保存。", duration=1, color="success")

    def save_stamina(**changes) -> StaminaSettings | None:
        try:
            settings = replace(store.stamina(account), **changes)
            store.set_stamina(account, settings)
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return None
        if "enabled" in changes:
            toast("行动力设置已保存。", duration=1, color="success")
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
        title = "至少保留的叶子数量"
        _put_setting(
            "input", RESERVE, title,
            put_input(
                RESERVE, type="number", value=settings.reserve_leaves,
                min=0, step=1, **{"aria-label": title},
            ).style("--input--"),
            "仅接受非负整数；留空或无效时保留上次设置。",
            scope=RESERVE_SCOPE,
        )
        pin_on_change(RESERVE, save_reserve, clear=True, serial_mode=True)

    def activate():
        try:
            store.activate(account, selected_id())
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return
        toast("已保存，下次启动月塔时使用。")
        render_profile_controls(gui)

    def import_file():
        upload = file_upload(
            "导入月塔装置方案",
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
        try:
            profile_id = selected_id()
            if profile_id is None:
                raise ProfileError("请先选择一个装置方案")
            content = store.export(profile_id)
        except (ProfileError, OSError) as exc:
            report_error(exc)
            return
        with popup("导出装置方案"):
            put_file("月塔装置方案.yaml", content, label="下载方案")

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

        with popup("编辑后另存为新方案", size="large"):
            put_text("填写实际队伍和优先顺序；保存会新增副本，保留原方案。")
            put_textarea(EDITOR, value=content, rows=20)
            put_buttons(["保存副本", "取消"], onclick=[save_copy, close_popup])

    with use_scope(SCOPE, clear=True):
        difficulty = "current"
        try:
            difficulty = store.difficulty(account)
        except (ProfileError, OSError) as exc:
            put_warning(str(exc))
        title = "新一期入场难度"
        labels = ("沿用当前档", "最高已解锁档", *(f"第{stage}档" for stage in range(1, 6)))
        _put_setting(
            "select", DIFFICULTY, title,
            put_select(
                DIFFICULTY,
                options=[{"label": label, "value": stage} for label, stage in zip(labels, DIFFICULTIES)],
                value=difficulty, **{"aria-label": title},
            ).style("--input--"),
            "按账号保存，只在选择阶段页面切换难度。固定档未解锁时暂停。",
        )
        pin_on_change(DIFFICULTY, save_difficulty, clear=True, serial_mode=True)

        with use_scope("group_automaton_tower_profile"):
            put_text("装置方案")
            put_text("按账号保存，下次启动时使用，不改变游戏配队。")
            put_html('<hr class="hr-group">')
            profiles = store.list_profiles()
            active = None
            active_read_error = False
            try:
                active = store.active_id(account)
                if active is not None:
                    store.load(active)
            except (ProfileError, OSError) as exc:
                put_warning(str(exc))
                active_read_error = True
            labels = {LEGACY: "原第一张策略"}
            for profile in profiles:
                label = ("内置示例：" if profile.builtin else "用户方案：") + profile.name
                if profile.error:
                    put_warning(profile.error)
                    label = "格式错误：" + profile.name
                if not profile.builtin:
                    label += " · " + profile.id.split(":", 1)[1][:6]
                labels[profile.id] = label
            active_value = active or LEGACY
            labels.setdefault(active_value, "当前方案无法读取")
            current_label = "无法读取" if active_read_error else labels[active_value]
            _put_setting(
                "select", SELECT, "选择方案",
                put_select(
                    SELECT, options=[{"label": label, "value": key} for key, label in labels.items()],
                    value=selected if selected in labels else active_value, **{"aria-label": "选择方案"},
                ).style("--input--"),
                f"当前使用：{current_label}。点击「使用所选方案」后，下次启动月塔时生效。",
            )
            put_buttons(
                [
                    {"label": "使用所选方案", "value": "activate", "color": "on"},
                    {"label": "导入方案", "value": "import", "color": "off"},
                    {"label": "导出所选", "value": "export", "color": "off"},
                    {"label": "复制并编辑", "value": "edit", "color": "off"},
                ],
                onclick=[activate, import_file, export_file, edit_copy], small=True,
            ).style("margin-top: .375rem")

        with use_scope("group_automaton_tower_stamina"):
            put_text("行动力设置")
            put_text("支持国服和国际服简中。按账号自动保存，下次启动生效。")
            put_html('<hr class="hr-group">')
            stamina = StaminaSettings()
            try:
                stamina = store.stamina(account)
            except (ProfileError, OSError) as exc:
                put_warning(str(exc))
            _put_toggle(
                REFILL, "行动力不足时用叶子补充", stamina.enabled,
                "每片补充 80 点，不会使用钻石。",
            )
            put_scope(RESERVE_SCOPE)
            render_reserve(stamina)
            pin_on_change(REFILL, save_refill, clear=True, serial_mode=True)

        with use_scope("group_automaton_tower_debug"):
            put_text("调试设置")
            put_text(
                f"资料库收录 {len(store.catalog.by_id)} 种装置。启用方案后，遇到未登记的装置会保存截图并停止。"
            )
            put_html('<hr class="hr-group">')
            enabled = False
            try:
                enabled = store.debug_enabled(account)
            except (ProfileError, OSError) as exc:
                put_warning(str(exc))
            _put_toggle(
                DEBUG, "记录装置调试截图", enabled,
                "自动保存，下次启动生效。记录每轮三选一、确认前画面和选择结果；截图路径见启动日志。",
            )
            pin_on_change(DEBUG, save_debug, clear=True, serial_mode=True)
