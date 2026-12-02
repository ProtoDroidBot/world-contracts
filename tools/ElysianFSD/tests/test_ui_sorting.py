from types import SimpleNamespace
import unittest

from PySide6.QtCore import QObject, Qt, Signal

from elysian_fsd.models import (
    FsdChangeSet,
    FsdDocument,
    FsdSchema,
    VerificationState,
)
from elysian_fsd.ui.app import (
    RecordModel,
    TableProfileModel,
    TypedSortFilterProxyModel,
    _bind_confirmed_filter,
)


def _document(records):
    return FsdDocument(
        table_name="testTable",
        logical_path="res:/staticdata/test.fsdbinary",
        source_sha256="test",
        schema=FsdSchema("test"),
        records=records,
        change_set=FsdChangeSet("testTable", "test"),
    )


def _keys_in_proxy_order(proxy, model):
    return [
        model.keys[proxy.mapToSource(proxy.index(row, 0)).row()]
        for row in range(proxy.rowCount())
    ]


class _FilterEditor(QObject):
    returnPressed = Signal()
    textChanged = Signal(str)

    def __init__(self):
        super().__init__()
        self._text = ""

    def text(self):
        return self._text

    def type_text(self, value):
        self._text = value
        self.textChanged.emit(value)


class UiSortingTests(unittest.TestCase):
    def test_filter_waits_for_enter_before_reprocessing_rows(self):
        resolver = SimpleNamespace(
            language="en-us",
            resolve=lambda value: {20: "Twenty", 100: "One hundred"}.get(value),
        )
        model = RecordModel(resolver)
        model.set_document(
            _document({1: {"nameID": 20}, 2: {"nameID": 100}})
        )
        proxy = TypedSortFilterProxyModel()
        proxy.setSourceModel(model)
        proxy.setFilterKeyColumn(-1)
        editor = _FilterEditor()
        _bind_confirmed_filter(editor, proxy)

        editor.type_text("Twenty")
        self.assertEqual(proxy.rowCount(), 2)

        editor.returnPressed.emit()
        self.assertEqual(proxy.rowCount(), 1)

    def test_table_row_counts_sort_numerically(self):
        model = TableProfileModel()
        model.rows = [
            SimpleNamespace(
                name=name,
                row_count=count,
                loader_module="loader",
                schema_fingerprint="1234567890abcdef",
                verification_state=VerificationState.UNCHECKED,
                writable=False,
            )
            for name, count in (("twenty", 20), ("hundred", 100), ("ten", 10))
        ]
        proxy = TypedSortFilterProxyModel()
        proxy.setSourceModel(model)

        proxy.sort(1, Qt.AscendingOrder)
        self.assertEqual(
            [proxy.index(row, 0).data() for row in range(proxy.rowCount())],
            ["ten", "twenty", "hundred"],
        )

    def test_record_ids_sort_numerically_in_both_directions(self):
        model = RecordModel()
        model.set_document(_document({20: {}, 100: {}, 2: {}, 10: {}}))
        proxy = TypedSortFilterProxyModel()
        proxy.setSourceModel(model)

        proxy.sort(0, Qt.AscendingOrder)
        self.assertEqual(
            _keys_in_proxy_order(proxy, model), [2, 10, 20, 100]
        )

        proxy.sort(0, Qt.DescendingOrder)
        self.assertEqual(
            _keys_in_proxy_order(proxy, model), [100, 20, 10, 2]
        )

    def test_record_numeric_fields_sort_by_value_not_display_text(self):
        model = RecordModel()
        model.set_document(
            _document(
                {
                    1: {"typeID": 20},
                    2: {"typeID": 100},
                    3: {"typeID": 10},
                }
            )
        )
        proxy = TypedSortFilterProxyModel()
        proxy.setSourceModel(model)

        proxy.sort(1, Qt.AscendingOrder)
        self.assertEqual(_keys_in_proxy_order(proxy, model), [3, 1, 2])

    def test_name_id_columns_show_and_filter_by_resolved_english_name(self):
        resolver = SimpleNamespace(
            language="en-us",
            resolve=lambda value: {20: "Twenty"}.get(value),
        )
        model = RecordModel(resolver)
        model.set_document(_document({1: {"nameID": 20}}))

        self.assertEqual(model.headerData(2, Qt.Horizontal), "nameID (en-us)")
        self.assertEqual(
            model.data(model.index(0, 2), Qt.DisplayRole), "Twenty"
        )
        self.assertEqual(
            model.data(model.index(0, 1), Qt.ToolTipRole), "Twenty"
        )

        proxy = TypedSortFilterProxyModel()
        proxy.setSourceModel(model)
        proxy.setFilterKeyColumn(-1)
        proxy.setFilterFixedString("Twenty")
        self.assertEqual(proxy.rowCount(), 1)


if __name__ == "__main__":
    unittest.main()
