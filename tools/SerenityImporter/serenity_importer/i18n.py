"""What language the importer window speaks, and where each half comes from.

Two different things are being translated here and they have different
authorities:

- **The window's own text** -- buttons, headers, dialogs -- is translated from
  the catalogue below. An English string is its own key, so the English UI is
  the source text rather than a lookup, and a key nobody translated falls back
  to English instead of showing a symbolic name.
- **A type's name, group and blurb** are not this module's to invent. They are
  the client's own localization, and `UiLanguage.name_language` says which
  language pickle a UI language reads them out of. `None` means "use the
  English text the audit already resolved", which is what Russian does: the
  Serenity client has no Russian FSD localization to read.

`NAME_LANGUAGES` is the one place that decides which extra language pickles an
audit carries. `SerenityAuditor` reads it, so adding a language here is what
makes its names available downstream -- there is no second list to update.

The translations are written by hand rather than fetched from a translation
service. That keeps the window working offline, with no key and no cached
service response in a git archive, at the cost of a manual pass whenever a
string is added. `tests/test_translations.py` is what stops that pass being
forgotten silently.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UiLanguage:
    """A language the window offers.

    `label` is written in the language itself: someone who needs the Russian UI
    is exactly the person who may not be able to find "Russian" in a list.
    """

    code: str
    label: str
    name_language: str | None


# English first, because it is the fallback for every string and every name.
UI_LANGUAGES: tuple[UiLanguage, ...] = (
    UiLanguage("en", "English", None),
    UiLanguage("ru", "Русский", None),
    UiLanguage("zh", "中文", "zh"),
)

DEFAULT_LANGUAGE = "en"

# The client localization languages an audit resolves names in, beyond the
# en-us it already reads. Derived, so it cannot drift from the table above.
NAME_LANGUAGES: tuple[str, ...] = tuple(
    dict.fromkeys(
        language.name_language
        for language in UI_LANGUAGES
        if language.name_language
    )
)


def ui_language(code: str) -> UiLanguage:
    """The language record for `code`, or English if it is not one we offer."""

    for language in UI_LANGUAGES:
        if language.code == code:
            return language
    return UI_LANGUAGES[0]


# English source string -> {language code: translation}. A string absent from a
# language, or a language absent from a string, renders as the English key.
TRANSLATIONS: dict[str, dict[str, str]] = {
    # -- Header ------------------------------------------------------------
    "Language": {"ru": "Язык", "zh": "语言"},
    (
        "Native cross-build FSD + SOF migration. Import the ships, "
        "not the regressions."
    ): {
        "ru": (
            "Нативная межбилдовая миграция FSD и SOF. Импортируйте корабли, "
            "а не регрессии."
        ),
        "zh": "跨版本的原生 FSD + SOF 迁移。只导入舰船，不导入退步。",
    },
    "Serenity client or EveJS folder": {
        "ru": "Папка клиента Serenity или EveJS",
        "zh": "Serenity 客户端或 EveJS 文件夹",
    },
    "Choose the Serenity EVE/tq folder, EVE folder, or its EveJS folder": {
        "ru": "Выберите папку Serenity EVE/tq, папку EVE или её папку EveJS",
        "zh": "请选择 Serenity 的 EVE/tq 文件夹、EVE 文件夹或其 EveJS 文件夹",
    },
    "Browse": {"ru": "Обзор", "zh": "浏览"},
    "Audit Serenity ships": {
        "ru": "Проверить корабли Serenity",
        "zh": "审查 Serenity 舰船",
    },
    "No source audit has been run.": {
        "ru": "Проверка источника ещё не выполнялась.",
        "zh": "尚未运行源审查。",
    },
    (
        "Source {source_version}/{source_build} ({region}) → target "
        "{target_version}/{target_build}: {modelled} published Serenity-only "
        "types, {compatible} dependency-compatible, {module_ready} of "
        "{module_total} hull-restricted modules, {size} of source-only asset "
        "references."
    ): {
        "ru": (
            "Источник {source_version}/{source_build} ({region}) → цель "
            "{target_version}/{target_build}: {modelled} опубликованных типов "
            "только из Serenity, {compatible} совместимы по зависимостям, "
            "{module_ready} из {module_total} модулей с привязкой к корпусу, "
            "{size} ссылок на ресурсы только из источника."
        ),
        "zh": (
            "源 {source_version}/{source_build}（{region}）→ 目标 "
            "{target_version}/{target_build}：{modelled} 个已发布的 Serenity "
            "独有类型，其中 {compatible} 个依赖兼容；{module_total} 个限定舰体"
            "模块中有 {module_ready} 个可用；{size} 的源端独有资源引用。"
        ),
    },
    # -- Installation status ----------------------------------------------
    (
        "INSTALLED · Serenity native ship layer is active · "
        "parent preserved: {parent} · bundle {bundle}"
    ): {
        "ru": (
            "УСТАНОВЛЕНО · активен нативный слой кораблей Serenity · "
            "родитель сохранён: {parent} · пакет {bundle}"
        ),
        "zh": (
            "已安装 · Serenity 原生舰船层处于活动状态 · "
            "已保留父层：{parent} · 安装包 {bundle}"
        ),
    },
    (
        "PATCHED · Serenity server fitting rules are installed on their own, "
        "with no ships · parent preserved: {parent} · bundle {bundle}"
    ): {
        "ru": (
            "ПРОПАТЧЕНО · правила фиттинга сервера Serenity установлены "
            "отдельно, без кораблей · родитель сохранён: {parent} · "
            "пакет {bundle}"
        ),
        "zh": (
            "已打补丁 · Serenity 服务端装配规则单独安装，未导入任何舰船 · "
            "已保留父层：{parent} · 安装包 {bundle}"
        ),
    },
    "TARGET OWNER · {application} · Serenity will layer on top of it.": {
        "ru": (
            "ВЛАДЕЛЕЦ ЦЕЛИ · {application} · Serenity встанет слоем поверх "
            "него."
        ),
        "zh": "目标所有者 · {application} · Serenity 将叠加在其之上。",
    },
    "TARGET UNOWNED · Serenity can be installed as a root layer.": {
        "ru": "ЦЕЛЬ БЕЗ ВЛАДЕЛЬЦА · Serenity можно установить как корневой слой.",
        "zh": "目标无所有者 · Serenity 可作为根层安装。",
    },
    "none": {"ru": "нет", "zh": "无"},
    "unknown": {"ru": "неизвестно", "zh": "未知"},
    # -- Selection toolbar -------------------------------------------------
    "Filter by name, group or type ID…": {
        "ru": "Фильтр по названию, группе или ID типа…",
        "zh": "按名称、分组或类型 ID 筛选…",
    },
    "Select all": {"ru": "Выбрать все", "zh": "全选"},
    "Select none": {"ru": "Снять выбор", "zh": "全不选"},
    "Invert": {"ru": "Инвертировать", "zh": "反选"},
    (
        "{selected} of {total} types · {modules} of {module_total} modules "
        "· {size}"
    ): {
        "ru": (
            "{selected} из {total} типов · {modules} из {module_total} "
            "модулей · {size}"
        ),
        "zh": (
            "{total} 个类型中已选 {selected} · {module_total} 个模块中已选 "
            "{modules} · {size}"
        ),
    },
    # -- Tree columns and rows --------------------------------------------
    "Type": {"ru": "Тип", "zh": "类型"},
    "Group": {"ru": "Группа", "zh": "分组"},
    "Type ID": {"ru": "ID типа", "zh": "类型 ID"},
    "New assets": {"ru": "Новые ресурсы", "zh": "新增资源"},
    "Status": {"ru": "Статус", "zh": "状态"},
    "Ready": {"ru": "Готов", "zh": "就绪"},
    "BLOCKED": {"ru": "ЗАБЛОКИРОВАН", "zh": "已阻止"},
    "Follows {hulls}": {
        "ru": "Следует за {hulls}",
        "zh": "随 {hulls} 一同导入",
    },
    "Dropped — its hull is not selected": {
        "ru": "Отброшен — его корпус не выбран",
        "zh": "已丢弃 — 未选择其舰体",
    },
    "Selected": {"ru": "Выбран", "zh": "已选择"},
    "Not selected": {"ru": "Не выбран", "zh": "未选择"},
    # -- Category sections -------------------------------------------------
    "Ships": {"ru": "Корабли", "zh": "舰船"},
    "Drones": {"ru": "Дроны", "zh": "无人机"},
    "Fighters": {"ru": "Истребители", "zh": "舰载机"},
    "Structures": {"ru": "Структуры", "zh": "建筑"},
    "Deployables": {"ru": "Развёртываемые объекты", "zh": "可部署物"},
    "the only category EveJS reads hull tables for": {
        "ru": "единственная категория, для которой EveJS читает таблицы корпусов",
        "zh": "EveJS 只为该类别读取舰体数据表",
    },
    "each also needs its abilities in two stores": {
        "ru": "каждому также нужны способности в двух хранилищах",
        "zh": "每个还需要在两处存储其能力",
    },
    "mobile tractor units": {
        "ru": "мобильные тягловые установки",
        "zh": "移动牵引装置",
    },
    "category {category}": {
        "ru": "категория {category}",
        "zh": "类别 {category}",
    },
    (
        "Modules  —  category 7, faction modules and precursor rigs, "
        "chosen in their own right"
    ): {
        "ru": (
            "Модули  —  категория 7, фракционные модули и оснастка "
            "предтеч, выбираются самостоятельно"
        ),
        "zh": (
            "模块  —  类别 7，海军模块与先驱者改装件，可独立选择"
        ),
    },
    (
        "Charges  —  category 8, Serenity ammunition; no model, so each "
        "brings only its icon"
    ): {
        "ru": (
            "Заряды  —  категория 8, боеприпасы Serenity; без модели, "
            "каждый приносит только свой значок"
        ),
        "zh": (
            "弹药  —  类别 8，Serenity 弹药；没有模型，每个只带来自己的图标"
        ),
    },
    (
        "Hull-restricted modules  —  not selectable, each one follows "
        "the hull it fits"
    ): {
        "ru": (
            "Модули с привязкой к корпусу  —  не выбираются, каждый следует "
            "за корпусом, на который ставится"
        ),
        "zh": (
            "限定舰体的模块  —  不可选择，每个都随其可装配的舰体一同导入"
        ),
    },
    "{skins} SKINs for {hulls} of these hulls, with {licences} licences.": {
        "ru": (
            "{skins} раскрасок для {hulls} из этих корпусов, с {licences} "
            "лицензиями."
        ),
        "zh": (
            "{skins} 个涂装，适用于其中 {hulls} 个舰体，附带 {licences} 张"
            "许可证。"
        ),
    },
    (
        "{count} will render in the hull's default livery: the target has no "
        "SOF faction for them."
    ): {
        "ru": (
            "{count} будут отображаться в стандартной раскраске корпуса: "
            "в целевой сборке нет их SOF-фракции."
        ),
        "zh": (
            "{count} 个将显示为舰体的默认涂装：目标端没有对应的 SOF 阵营。"
        ),
    },
    "SKINs  —  not selectable, each one follows the hull it dresses": {
        "ru": (
            "SKIN-раскраски  —  не выбираются, каждая следует за корпусом, "
            "который она красит"
        ),
        "zh": "SKIN 涂装  —  不可选择，每个都随其所涂装的舰体一同导入",
    },
    (
        "Serenity SKINs for hulls you already have  —  all or nothing, off "
        "by default"
    ): {
        "ru": (
            "SKIN-раскраски Serenity для корпусов, которые у вас уже есть  "
            "—  всё или ничего, по умолчанию выключено"
        ),
        "zh": (
            "适用于你已拥有舰体的 Serenity SKIN 涂装  —  全选或全不选，"
            "默认关闭"
        ),
    },
    (
        "{skins} SKINs across {hulls} hulls, {structures} of them structure "
        "liveries with no known way to wear them"
    ): {
        "ru": (
            "{skins} раскрасок для {hulls} корпусов, из них {structures} "
            "для структур — способ их надеть неизвестен"
        ),
        "zh": (
            "{skins} 个涂装，覆盖 {hulls} 个舰体，其中 {structures} 个为建筑"
            "涂装，目前没有已知的使用方式"
        ),
    },
    "{count} SKINs": {"ru": "{count} раскрасок", "zh": "{count} 个涂装"},
    "{count} SKINs for your own hulls": {
        "ru": "{count} раскрасок для ваших собственных корпусов",
        "zh": "{count} 个用于你自己舰体的涂装",
    },
    "default livery": {"ru": "стандартная раскраска", "zh": "默认涂装"},
    "structure livery, cannot be worn": {
        "ru": "раскраска структуры, надеть нельзя",
        "zh": "建筑涂装，无法使用",
    },
    "Generated data changes": {
        "ru": "Сгенерированные изменения данных",
        "zh": "生成的数据变更",
    },
    "Follows selected types; not selectable": {
        "ru": "Следует за выбранными типами; не выбирается",
        "zh": "随所选类型而定；不可选择",
    },
    "Turret dogma data overlay": {
        "ru": "Наложение dogma-данных турелей",
        "zh": "炮塔 dogma 数据覆盖",
    },
    "Serenity powergrid on turrets the target already has": {
        "ru": (
            "Значения энергосети Serenity для турелей, которые уже есть "
            "в целевой сборке"
        ),
        "zh": "为目标端已有的炮塔套用 Serenity 的能量栅格数值",
    },
    "Server code patches": {
        "ru": "Патчи серверного кода",
        "zh": "服务端代码补丁",
    },
    "Carried by an import, or applied on their own from the button": {
        "ru": (
            "Устанавливаются вместе с импортом или отдельно этой кнопкой"
        ),
        "zh": "随导入一起安装，或用此按钮单独应用",
    },
    # Server patch statuses. The English text stays the value the adapter
    # reports and the window branches on; only the display is translated.
    "Applied": {"ru": "Установлен", "zh": "已应用"},
    "Not applied yet": {"ru": "Ещё не установлен", "zh": "尚未应用"},
    "Incomplete": {"ru": "Неполный", "zh": "不完整"},
    "Not needed by this EveJS version": {
        "ru": "Не требуется для этой версии EveJS",
        "zh": "此 EveJS 版本不需要",
    },
    "Target file missing": {
        "ru": "Целевой файл отсутствует",
        "zh": "目标文件缺失",
    },
    "Could not inspect target file": {
        "ru": "Не удалось прочитать целевой файл",
        "zh": "无法检查目标文件",
    },
    # -- Detail panel ------------------------------------------------------
    "Serenity type {type_id}": {
        "ru": "Тип Serenity {type_id}",
        "zh": "Serenity 类型 {type_id}",
    },
    "Ready to import": {"ru": "Готов к импорту", "zh": "可以导入"},
    "Blocked — cannot be imported": {
        "ru": "Заблокирован — импорт невозможен",
        "zh": "已阻止 — 无法导入",
    },
    "Follows its hull": {
        "ru": "Следует за своим корпусом",
        "zh": "随其舰体一同导入",
    },
    "Blocked": {"ru": "Заблокирован", "zh": "已阻止"},
    (
        "Not selectable. It reached the plan by following its fitting "
        "restriction back to a hull this import installs, so it is "
        "carried when that hull is and dropped when it is not."
    ): {
        "ru": (
            "Не выбирается. Он попал в план потому, что его ограничение "
            "фиттинга ведёт назад к корпусу, который устанавливает этот "
            "импорт: он переносится вместе с этим корпусом и отбрасывается "
            "вместе с ним."
        ),
        "zh": (
            "不可选择。它是沿着自身的装配限制回溯到本次导入所安装的舰体才进入"
            "计划的，因此该舰体导入时它随之导入，该舰体被排除时它随之丢弃。"
        ),
    },
    (
        "Selectable in its own right. It reached the plan by rule rather "
        "than through a hull, so ticking and unticking it is what carries "
        "and drops it."
    ): {
        "ru": (
            "Выбирается самостоятельно. Он попал в план по правилу, а не "
            "через корпус, поэтому его перенос и отбрасывание решает сама "
            "галочка."
        ),
        "zh": (
            "可独立选择。它是按规则进入计划的，而不是通过某个舰体，"
            "因此勾选与取消勾选就决定它是否导入。"
        ),
    },
    "Icon resource": {"ru": "Ресурс иконки", "zh": "图标资源"},
    "already in the target": {
        "ru": "уже есть в целевой сборке",
        "zh": "目标中已存在",
    },
    "Category": {"ru": "Категория", "zh": "类别"},
    "Market group": {"ru": "Рыночная группа", "zh": "市场分组"},
    "Icon ID": {"ru": "ID иконки", "zh": "图标 ID"},
    "Graphic ID": {"ru": "ID графики", "zh": "图形 ID"},
    "SOF DNA": {"ru": "SOF DNA", "zh": "SOF DNA"},
    "Material set": {"ru": "Набор материалов", "zh": "材质集"},
    "New client assets": {
        "ru": "Новые клиентские ресурсы",
        "zh": "新增客户端资源",
    },
    "Paths the target already has, newer": {
        "ru": "Пути, которые уже есть в цели и новее",
        "zh": "目标端已有且更新的路径",
    },
    "Referenced but absent from the source": {
        "ru": "Упомянуты, но отсутствуют в источнике",
        "zh": "被引用但源端缺失",
    },
    "Restriction": {"ru": "Ограничение", "zh": "装配限制"},
    "{count} files ({size})": {
        "ru": "{count} файл(ов) ({size})",
        "zh": "{count} 个文件（{size}）",
    },
    "{count} retained": {"ru": "{count} сохранено", "zh": "保留 {count} 个"},
    "{count} paths": {"ru": "{count} путей", "zh": "{count} 条路径"},
    "by ship {restriction} — fits {hulls}": {
        "ru": "по {restriction} корабля — подходит к {hulls}",
        "zh": "按舰船{restriction} — 可装配于 {hulls}",
    },
    "nothing": {"ru": "ничему", "zh": "无"},
    "FSD records to import": {
        "ru": "Записи FSD для импорта",
        "zh": "待导入的 FSD 记录",
    },
    "Membership records": {"ru": "Записи принадлежности", "zh": "归属记录"},
    "Missing in the target": {"ru": "Отсутствует в цели", "zh": "目标端缺失"},
    "Warnings": {"ru": "Предупреждения", "zh": "警告"},
    "Blockers": {"ru": "Блокировки", "zh": "阻止项"},
    "{title} ({count})": {"ru": "{title} ({count})", "zh": "{title}（{count}）"},
    # -- Footer buttons ----------------------------------------------------
    "Export audit JSON": {
        "ru": "Экспорт JSON проверки",
        "zh": "导出审查 JSON",
    },
    "Build verified Serenity pack": {
        "ru": "Собрать проверенный пакет Serenity",
        "zh": "构建已验证的 Serenity 包",
    },
    (
        "Compile FSD, localization, Info Bubbles, native SOF, server "
        "authority, market data, assets, and the removable bundle."
    ): {
        "ru": (
            "Компиляция FSD, локализации, Info Bubbles, нативного SOF, "
            "серверных данных, рыночных данных, ресурсов и съёмного пакета."
        ),
        "zh": (
            "编译 FSD、本地化、信息气泡、原生 SOF、服务端权威数据、市场数据、"
            "资源以及可移除的安装包。"
        ),
    },
    "Apply missing server patches": {
        "ru": "Установить недостающие серверные патчи",
        "zh": "应用缺失的服务端补丁",
    },
    "Remove server patches": {
        "ru": "Удалить серверные патчи",
        "zh": "移除服务端补丁",
    },
    (
        "Restore the server source exactly as it was before these "
        "patches were applied."
    ): {
        "ru": (
            "Восстановить исходный код сервера ровно в том виде, в каком он "
            "был до применения этих патчей."
        ),
        "zh": "将服务端源码精确还原到应用这些补丁之前的状态。",
    },
    "Update server patches": {
        "ru": "Обновить серверные патчи",
        "zh": "更新服务端补丁",
    },
    (
        "Replace the installed layer with one that also carries {patches}. "
        "The current layer is removed first, so the server source is "
        "restored and re-patched from a single baseline."
    ): {
        "ru": (
            "Заменить установленный слой на слой, который также содержит "
            "{patches}. Текущий слой сначала удаляется, поэтому исходный код "
            "сервера восстанавливается и патчится заново из одного эталона."
        ),
        "zh": (
            "将已安装的层替换为同时包含 {patches} 的层。当前层会先被移除，"
            "因此服务端源码会从同一份基线还原并重新打补丁。"
        ),
    },
    (
        "Install {patches} as their own removable layer, without importing "
        "any ships."
    ): {
        "ru": (
            "Установить {patches} как отдельный съёмный слой, без импорта "
            "кораблей."
        ),
        "zh": "将 {patches} 作为独立的可移除层安装，不导入任何舰船。",
    },
    (
        "Every fitting rule this tool installs is already in the target, or "
        "its hook site is in a state the adapter refuses to guess at."
    ): {
        "ru": (
            "Каждое правило фиттинга, которое ставит этот инструмент, уже "
            "есть в цели, либо его точка внедрения в состоянии, которое "
            "адаптер отказывается угадывать."
        ),
        "zh": (
            "本工具安装的每条装配规则要么目标端已有，要么其挂载点处于适配器"
            "拒绝臆测的状态。"
        ),
    },
    "Install prepared pack": {
        "ru": "Установить подготовленный пакет",
        "zh": "安装已准备的包",
    },
    "Verify installed pack": {
        "ru": "Проверить установленный пакет",
        "zh": "校验已安装的包",
    },
    "Remove Serenity only": {
        "ru": "Удалить только Serenity",
        "zh": "仅移除 Serenity",
    },
    "Remove a layer from another folder…": {
        "ru": "Удалить слой из другой папки…",
        "zh": "移除其他文件夹安装的层…",
    },
    (
        "Two EveJS folders can be pointed at one EVE client. A layer applied "
        "from the other folder is written into that shared client, and its "
        "record stays behind in the folder that applied it, so this one "
        "cannot see it. Point this at that folder to remove the layer whole."
    ): {
        "ru": (
            "Две папки EveJS могут указывать на один клиент EVE. Слой, "
            "установленный из другой папки, записан в этот общий клиент, а "
            "его запись осталась в той папке, поэтому здесь она не видна. "
            "Укажите ту папку, чтобы удалить слой целиком."
        ),
        "zh": (
            "两个 EveJS 文件夹可以指向同一个 EVE 客户端。另一个文件夹安装的层"
            "写入了这个共享客户端，而它的所有权记录留在了那个文件夹里，因此"
            "这里看不到它。指向那个文件夹即可完整移除该层。"
        ),
    },
    # -- Progress and console ---------------------------------------------
    "Ready.": {"ru": "Готово.", "zh": "就绪。"},
    "Compiler, native verification, deployment, and rollback output.": {
        "ru": "Вывод компилятора, нативной проверки, установки и отката.",
        "zh": "编译器、原生校验、部署与回滚的输出。",
    },
    "{label} complete.": {"ru": "{label}: готово.", "zh": "{label} 完成。"},
    "{label} failed.": {
        "ru": "{label}: сбой.",
        "zh": "{label} 失败。",
    },
    "{label} failed": {"ru": "{label}: сбой", "zh": "{label} 失败"},
    (
        "The operation stopped safely. See the output panel for the exact "
        "compiler or deployment error."
    ): {
        "ru": (
            "Операция остановлена безопасно. Точную ошибку компилятора или "
            "установки смотрите в панели вывода."
        ),
        "zh": "操作已安全停止。具体的编译或部署错误请查看输出面板。",
    },
    "Wrote {path}": {"ru": "Записано {path}", "zh": "已写入 {path}"},
    # -- Dialogs -----------------------------------------------------------
    "Choose Serenity client or EveJS folder": {
        "ru": "Выберите папку клиента Serenity или EveJS",
        "zh": "选择 Serenity 客户端或 EveJS 文件夹",
    },
    "Choose Serenity client": {
        "ru": "Выберите клиент Serenity",
        "zh": "选择 Serenity 客户端",
    },
    "Choose the Serenity EVE/tq folder, EVE folder, or its EveJS folder first.": {
        "ru": (
            "Сначала выберите папку Serenity EVE/tq, папку EVE или её папку "
            "EveJS."
        ),
        "zh": "请先选择 Serenity 的 EVE/tq 文件夹、EVE 文件夹或其 EveJS 文件夹。",
    },
    "Serenity audit failed": {
        "ru": "Проверка Serenity не удалась",
        "zh": "Serenity 审查失败",
    },
    "Export audit": {"ru": "Экспорт проверки", "zh": "导出审查结果"},
    "Nothing selected": {"ru": "Ничего не выбрано", "zh": "未选择任何内容"},
    (
        "Select at least one type. A build with none selected would still "
        "take ownership of the target and would have to be rolled back to "
        "remove."
    ): {
        "ru": (
            "Выберите хотя бы один тип. Сборка без выбранных типов всё равно "
            "заберёт владение целью, и убрать её можно будет только откатом."
        ),
        "zh": (
            "请至少选择一个类型。未选择任何类型的构建仍会取得目标的所有权，"
            "只能通过回滚才能移除。"
        ),
    },
    "Choose a prepared Serenity bundle": {
        "ru": "Выберите подготовленный пакет Serenity",
        "zh": "选择已准备好的 Serenity 安装包",
    },
    "Serenity fitting rule warning": {
        "ru": "Предупреждение о правиле фиттинга Serenity",
        "zh": "Serenity 装配规则警告",
    },
    "Everything else in this pack is unaffected and rolls back normally.": {
        "ru": (
            "Всё остальное в этом пакете не затронуто и откатывается как "
            "обычно."
        ),
        "zh": "该安装包中的其余部分不受影响，可正常回滚。",
    },
    (
        "Restore the EveJS server source exactly as it was before the "
        "Serenity fitting rules were applied?"
    ): {
        "ru": (
            "Восстановить исходный код сервера EveJS ровно в том виде, в "
            "каком он был до применения правил фиттинга Serenity?"
        ),
        "zh": (
            "是否将 EveJS 服务端源码精确还原到应用 Serenity 装配规则之前的"
            "状态？"
        ),
    },
    (
        "Install these EveJS server patches as their own removable layer, "
        "with no ships and no market rows?"
    ): {
        "ru": (
            "Установить эти патчи сервера EveJS как отдельный съёмный слой, "
            "без кораблей и без рыночных строк?"
        ),
        "zh": (
            "是否将这些 EveJS 服务端补丁作为独立的可移除层安装，不含舰船，"
            "也不含市场条目？"
        ),
    },
    (
        "Close EveJS first. The layer records the exact bytes it replaced "
        "and can be removed from this same button."
    ): {
        "ru": (
            "Сначала закройте EveJS. Слой записывает точные заменённые байты "
            "и снимается той же кнопкой."
        ),
        "zh": (
            "请先关闭 EveJS。该层会记录其替换的确切字节，并可用同一个按钮"
            "移除。"
        ),
    },
    "Remove Serenity ship layer": {
        "ru": "Удалить слой кораблей Serenity",
        "zh": "移除 Serenity 舰船层",
    },
    (
        "Remove all Serenity ships, assets, market rows, and server records, "
        "then restore the exact parent Item Forge state?"
    ): {
        "ru": (
            "Удалить все корабли, ресурсы, рыночные строки и серверные записи "
            "Serenity, а затем восстановить точное родительское состояние "
            "Item Forge?"
        ),
        "zh": (
            "是否移除所有 Serenity 舰船、资源、市场条目和服务端记录，"
            "然后精确还原父层 Item Forge 的状态？"
        ),
    },
    # -- Removing a layer another EveJS folder applied ----------------------
    "Choose the EveJS folder that applied the layer": {
        "ru": "Выберите папку EveJS, из которой установлен слой",
        "zh": "请选择安装该层的 EveJS 文件夹",
    },
    "That is this EveJS folder": {
        "ru": "Это и есть текущая папка EveJS",
        "zh": "这就是当前的 EveJS 文件夹",
    },
    (
        "This folder's own layers are removed with the other buttons. Choose "
        "the folder the layer was applied from."
    ): {
        "ru": (
            "Собственные слои этой папки удаляются другими кнопками. "
            "Выберите папку, из которой был установлен слой."
        ),
        "zh": (
            "本文件夹自己的层请用其他按钮移除。请选择安装该层的那个文件夹。"
        ),
    },
    "No Serenity layer there": {
        "ru": "Там нет слоя Serenity",
        "zh": "那里没有 Serenity 层",
    },
    (
        "{folder} has no active Serenity import recorded in it. What it holds "
        "instead: {owner}."
    ): {
        "ru": (
            "В {folder} нет записи об активном импорте Serenity. "
            "Вместо этого там: {owner}."
        ),
        "zh": "{folder} 中没有记录活动的 Serenity 导入。它记录的是：{owner}。",
    },
    "no Elysian layer at all": {
        "ru": "вообще никакого слоя Elysian",
        "zh": "完全没有 Elysian 层",
    },
    "That layer is server patches only": {
        "ru": "Этот слой — только серверные патчи",
        "zh": "该层只包含服务端补丁",
    },
    (
        "{folder} holds the Serenity server-patch layer, which writes nothing "
        "into the shared EVE client. Remove it from its own folder."
    ): {
        "ru": (
            "В {folder} находится слой серверных патчей Serenity, который "
            "ничего не пишет в общий клиент EVE. Удалите его из его "
            "собственной папки."
        ),
        "zh": (
            "{folder} 中是 Serenity 服务端补丁层，它不会写入共享的 EVE "
            "客户端。请在它自己的文件夹中移除。"
        ),
    },
    "Remove another folder's Serenity layer": {
        "ru": "Удалить слой Serenity из другой папки",
        "zh": "移除其他文件夹的 Serenity 层",
    },
    (
        "{folder} applied a Serenity layer on {created} that installed "
        "{count} types into the EVE client this folder also uses.\n\n"
        "Removing it restores that folder's server files and market rows as "
        "well as the shared client — the layer comes off whole or not at "
        "all. Close EveJS and the client in both folders first."
    ): {
        "ru": (
            "{folder} установила слой Serenity {created}, добавив {count} "
            "типов в клиент EVE, который использует и эта папка.\n\n"
            "Удаление восстановит серверные файлы и рыночные строки той "
            "папки вместе с общим клиентом — слой снимается целиком или "
            "никак. Сначала закройте EveJS и клиент в обеих папках."
        ),
        "zh": (
            "{folder} 于 {created} 安装了一个 Serenity 层，向本文件夹同样"
            "使用的 EVE 客户端写入了 {count} 个类型。\n\n"
            "移除它会连同共享客户端一起还原那个文件夹的服务端文件和市场条目"
            "——该层要么整体移除，要么不动。请先关闭两个文件夹中的 EveJS "
            "和客户端。"
        ),
    },
    (
        "Nothing to import: the target already contains every modelled type "
        "this source offers. If you did not import them here, the EVE client "
        "may carry a layer applied from another EveJS folder — its record "
        "stays in that folder, so this one reads the target as unowned. "
        "\"Remove a layer from another folder…\" takes it off."
    ): {
        "ru": (
            "Импортировать нечего: цель уже содержит все моделируемые типы, "
            "которые предлагает этот источник. Если вы не импортировали их "
            "здесь, клиент EVE может нести слой, установленный из другой "
            "папки EveJS — его запись осталась в той папке, поэтому здесь "
            "цель выглядит незанятой. Кнопка «Удалить слой из другой "
            "папки…» снимет его."
        ),
        "zh": (
            "没有可导入的内容：目标已包含该源提供的全部带模型类型。如果不是"
            "你在这里导入的，那么这个 EVE 客户端可能带有从另一个 EveJS "
            "文件夹安装的层——它的所有权记录留在那个文件夹里，所以这里会把"
            "目标读作无归属。用“移除其他文件夹安装的层…”即可卸载。"
        ),
    },
    # -- Progress labels, which double as command labels -------------------
    "Install Serenity pack": {
        "ru": "Установка пакета Serenity",
        "zh": "安装 Serenity 包",
    },
    "Verify installed Serenity pack": {
        "ru": "Проверка установленного пакета Serenity",
        "zh": "校验已安装的 Serenity 包",
    },
    "Apply Serenity server patches": {
        "ru": "Установка серверных патчей Serenity",
        "zh": "应用 Serenity 服务端补丁",
    },
    "Remove Serenity server patches": {
        "ru": "Удаление серверных патчей Serenity",
        "zh": "移除 Serenity 服务端补丁",
    },
    "Remove Serenity pack": {
        "ru": "Удаление пакета Serenity",
        "zh": "移除 Serenity 包",
    },
}


class Translator:
    """Turns an English source string into the chosen language.

    Callable, so call sites read as `self.tr("Browse")`. Formatting is done
    here rather than by the caller because a translation may need its
    placeholders in a different order than English puts them.
    """

    __slots__ = ("language",)

    def __init__(self, code: str = DEFAULT_LANGUAGE) -> None:
        self.language = ui_language(code)

    @property
    def code(self) -> str:
        return self.language.code

    @property
    def name_language(self) -> str | None:
        return self.language.name_language

    def __call__(self, text: str, **values: object) -> str:
        translated = TRANSLATIONS.get(text, {}).get(self.language.code, text)
        return translated.format(**values) if values else translated
