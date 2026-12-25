"""End-to-end UI, canvas interaction, and async TracerEngine tests."""

from __future__ import annotations

from pathlib import Path

import cv2
import pytest
from moduslot.core import paths
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QFileDialog, QMessageBox

from tests.test_vision import _make_oval_image
from tracer.canvas import (
    TOOL_BRUSH,
    TOOL_CENTERLINE,
    TOOL_ERASER,
    TOOL_PAN,
    TOOL_PERSPECTIVE,
    TOOL_POWERBASE,
    TOOL_RULER,
    snap_point_to_angle_step,
)
from tracer.engine import TracerEngine
from tracer.models import PerspectiveQuad, SolveResult
from tracer.module import TracerSummaryCard
from tracer.view import TracerView


def _send_mouse(widget, event_type, pos: QPointF, button=Qt.MouseButton.LeftButton) -> None:
    ev = QMouseEvent(
        event_type,
        pos,
        pos,
        button,
        button if event_type != QMouseEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    if event_type == QMouseEvent.Type.MouseButtonPress:
        widget.mousePressEvent(ev)
    elif event_type == QMouseEvent.Type.MouseMove:
        widget.mouseMoveEvent(ev)
    else:
        widget.mouseReleaseEvent(ev)


def test_engine_and_view_end_to_end(qtbot, tmp_path: Path, monkeypatch) -> None:
    """Load PNG -> async extract -> async fit -> BOM -> Track Designer hand-off -> save."""
    runtime_root = tmp_path / ".moduslot"
    monkeypatch.setenv(paths.ENV_HOME, str(runtime_root))
    paths.set_runtime_root(runtime_root)
    paths.ensure_runtime_directories()

    img_path = tmp_path / "oval_track.png"
    cv2.imwrite(str(img_path), _make_oval_image(thickness=24))

    db_manager = DatabaseManager()
    migrations_dir = Path(__file__).resolve().parents[1] / "tracer" / "migrations"
    scripts = [p.read_text(encoding="utf-8") for p in sorted(migrations_dir.glob("*.sql"))]
    db_manager.run_migrations("tracer", scripts)
    conn = db_manager.get_connection("tracer")

    bus = EventBus()
    handoffs: list[tuple[str, dict[str, object]]] = []
    toasts: list[tuple[str, str, str]] = []
    bus.module_switch_requested.connect(lambda mid, payload: handoffs.append((mid, payload)))
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    engine = TracerEngine()
    engine.initialize(db_conn=conn, event_bus=bus)
    view = TracerView(engine=engine, event_bus=bus)
    view.resize(640, 480)
    qtbot.addWidget(view)

    try:
        # Guard rails before image is loaded
        assert view.export_to_track_designer() is None
        assert view.save_track_dialog() is False
        assert view.export_bom_dialog("csv") is False
        assert view.load_image_file(tmp_path / "missing.png") is False
        engine.start_extract_async()
        engine.start_solve_async()

        # Open image via mocked QFileDialog
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(img_path), ""))
        assert view.open_image_dialog() is True
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: ("", ""))
        assert view.open_image_dialog() is False

        # Async extract via QThread (twice in a row to guard against Shiboken deleted-item crash)
        with qtbot.waitSignal(engine.extraction_ready, timeout=5000):
            view.run_extract()
        with qtbot.waitSignal(engine.extraction_ready, timeout=5000):
            view.run_extract()
        assert engine.extracted is not None
        assert engine.extracted.is_closed is True

        # Async solve via QThread
        with qtbot.waitSignal(engine.solve_ready, timeout=10000):
            view.run_fit()
        assert engine.solve_result is not None
        assert engine.solve_result.success is True
        assert view.dock.bom_table.rowCount() == len(engine.solve_result.bom)
        assert view.dock.btn_send_designer.isEnabled() is True
        assert engine.history.count_imports() == 1

        # Hand-off to Track Designer
        payload = view.export_to_track_designer()
        assert payload is not None
        assert len(handoffs) == 1
        assert handoffs[0][0] == "track_designer"
        assert Path(str(handoffs[0][1]["track_path"])).is_file()
        assert view.is_dirty() is False

        # Save Track JSON & Export BOM via mocked QFileDialog
        out_track = tmp_path / "saved_oval.json"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(out_track), ""))
        assert view.save_track_dialog() is True
        assert out_track.is_file()

        out_csv = tmp_path / "bom.csv"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(out_csv), ""))
        assert view.export_bom_dialog("csv") is True
        assert out_csv.is_file()

        out_json = tmp_path / "bom.json"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(out_json), ""))
        assert view.export_bom_dialog("json") is True
        assert out_json.is_file()

        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: ("", ""))
        assert view.save_track_dialog() is False
        assert view.export_bom_dialog("csv") is False

        # Dock controls & signals
        view.dock.brand_combo.setCurrentIndex(1)
        view.dock.system_combo.setCurrentIndex(0)
        view.dock.seg_mode_combo.setCurrentIndex(1)
        view.dock.threshold_spin.setValue(5)
        view.dock.morph_spin.setValue(7)
        view.dock.cal_mode_combo.setCurrentIndex(1)
        view.dock.ruler_len_spin.setValue(500.0)
        view.dock.opacity_slider.setValue(60)
        view.dock.btn_clear_quad.click()
        view.dock.btn_clear_mask.click()
        assert view.tracer_engine is engine

        # Failed solve display path
        failed_res = SolveResult(
            success=False,
            is_closed=False,
            pieces=[],
            bom=[],
            gap_mm=0.0,
            angle_deflection_deg=0.0,
            fitted_length_mm=0.0,
            target_length_mm=0.0,
            mean_deviation_mm=0.0,
            bridge_count=0,
            brand_id="scalextric",
            system_id="scalextric_sport_132",
            failure_reason="test failure",
        )
        view.dock.update_solve_result(failed_res)
        assert "Failed" in view.dock.lbl_status.text()

        # Interactive canvas mouse events across all tool modes
        view.canvas.set_tool_mode(TOOL_PERSPECTIVE)
        for pt in (
            QPointF(20, 20),
            QPointF(200, 20),
            QPointF(200, 160),
            QPointF(20, 160),
        ):
            _send_mouse(view.canvas, QMouseEvent.Type.MouseButtonPress, pt)
        assert engine.perspective_quad is not None

        view.canvas.set_tool_mode(TOOL_RULER)
        _send_mouse(view.canvas, QMouseEvent.Type.MouseButtonPress, QPointF(30, 30))
        _send_mouse(view.canvas, QMouseEvent.Type.MouseMove, QPointF(130, 30))
        _send_mouse(view.canvas, QMouseEvent.Type.MouseButtonRelease, QPointF(130, 30))
        assert engine.calibration.ruler_p1 is not None

        # Restore extracted view on canvas before testing brush/eraser & centerline soft-drag
        assert engine.extracted is not None
        view.canvas.display_extracted(engine.extracted)

        for mode in (TOOL_BRUSH, TOOL_ERASER):
            view.canvas.set_tool_mode(mode)
            view.dock.brush_size_slider.setValue(14)
            assert view.canvas._brush_radius_px == 14
            assert view.dock.lbl_brush_size.text() == "14 px"
            assert view.canvas._display_mask is not None
            before_nz = int((view.canvas._display_mask > 0).sum())
            _send_mouse(view.canvas, QMouseEvent.Type.MouseButtonPress, QPointF(80, 80))
            _send_mouse(view.canvas, QMouseEvent.Type.MouseMove, QPointF(90, 80))
            _send_mouse(view.canvas, QMouseEvent.Type.MouseButtonRelease, QPointF(90, 80))
            assert view.canvas._brush_cursor_item is not None
            assert view.canvas._brush_cursor_item.isVisible() is True
            assert view.canvas._brush_cursor_item.rect().width() == pytest.approx(28.0)
            after_nz = int((view.canvas._display_mask > 0).sum())
            if mode == TOOL_BRUSH:
                assert after_nz >= before_nz
            else:
                assert after_nz <= before_nz

        # Undo & Redo brush strokes
        assert view.action_undo.isEnabled() is True
        after_erase_nz = int((view.canvas._display_mask > 0).sum())
        view.undo_brush()
        assert view.action_redo.isEnabled() is True
        view.redo_brush()
        assert int((view.canvas._display_mask > 0).sum()) == after_erase_nz
        view.canvas.leaveEvent(QEvent(QEvent.Type.Leave))
        assert view.canvas._brush_cursor_item is not None
        assert view.canvas._brush_cursor_item.isVisible() is False

        # Edit centerline: variable radius, right-click pins, straighten, smooth, undo/redo
        view.canvas.set_tool_mode(TOOL_CENTERLINE)
        view.canvas.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_BracketRight, Qt.KeyboardModifier.NoModifier)
        )
        assert view.canvas.soft_drag_radius == 14
        assert view.dock.soft_radius_spin.value() == 14
        view.canvas.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_BracketLeft, Qt.KeyboardModifier.NoModifier)
        )
        assert view.canvas.soft_drag_radius == 12

        if engine.extracted and len(engine.extracted.centerline_px) > 10:
            # Right-click to pin two anchors and verify straighten_between_pins + smooth_centerline
            p_a = view.canvas._centerline_pts[0]
            p_b = view.canvas._centerline_pts[6]
            _send_mouse(
                view.canvas,
                QMouseEvent.Type.MouseButtonPress,
                QPointF(view.canvas.mapFromScene(QPointF(p_a[0], p_a[1]))),
                button=Qt.MouseButton.RightButton,
            )
            _send_mouse(
                view.canvas,
                QMouseEvent.Type.MouseButtonPress,
                QPointF(view.canvas.mapFromScene(QPointF(p_b[0], p_b[1]))),
                button=Qt.MouseButton.RightButton,
            )
            assert len(view.canvas.pinned_indices) == 2

            # Soft drag respects pinned anchor (pinned point 0 must not move)
            pin0_idx = view.canvas.pinned_indices[0]
            pin0_before = view.canvas._centerline_pts[pin0_idx]
            view.canvas._apply_soft_centerline_drag(
                (pin0_idx + 2) % len(view.canvas._centerline_pts), 8.0, 8.0
            )
            assert view.canvas._centerline_pts[pin0_idx] == pin0_before

            # Straighten between pins, smooth, undo, redo, clear pins
            assert view.canvas.straighten_between_pins() is True
            assert view.canvas.smooth_centerline() is True
            view.undo_brush()
            view.redo_brush()
            view.canvas.clear_pins()
            assert view.canvas.pinned_indices == []

            before_pts = list(view.canvas._centerline_pts)
            view.canvas._apply_soft_centerline_drag(0, 10.0, 10.0)
            moved_count = sum(
                1
                for a, b in zip(before_pts, view.canvas._centerline_pts, strict=False)
                if abs(a[0] - b[0]) > 0.1 or abs(a[1] - b[1]) > 0.1
            )
            assert moved_count >= 5
            p0 = view.canvas._centerline_pts[0]
            vp = view.canvas.mapFromScene(QPointF(p0[0], p0[1]))
            _send_mouse(view.canvas, QMouseEvent.Type.MouseButtonPress, QPointF(vp))
            _send_mouse(view.canvas, QMouseEvent.Type.MouseMove, QPointF(vp.x() + 5, vp.y() + 5))
            _send_mouse(
                view.canvas, QMouseEvent.Type.MouseButtonRelease, QPointF(vp.x() + 5, vp.y() + 5)
            )

        # Manual Powerbase placement locks position; Right-click / F / button flips protrusion side
        view.canvas.set_tool_mode(TOOL_POWERBASE)
        _send_mouse(view.canvas, QMouseEvent.Type.MouseButtonPress, QPointF(120, 90))
        assert engine.manual_powerbase_px is not None
        assert engine.powerbase_flipped is False
        _send_mouse(
            view.canvas,
            QMouseEvent.Type.MouseButtonPress,
            QPointF(120, 90),
            button=Qt.MouseButton.RightButton,
        )
        assert engine.powerbase_flipped is True
        view.canvas.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F, Qt.KeyboardModifier.NoModifier)
        )
        assert engine.powerbase_flipped is False
        view.dock.btn_flip_powerbase.click()
        assert engine.powerbase_flipped is True
        locked_pb = engine.manual_powerbase_px
        re_ext = engine.extract_sync()
        assert re_ext.powerbase_pos_px == locked_pb
        view.dock.btn_auto_powerbase.click()
        assert engine.manual_powerbase_px is None
        assert engine.powerbase_flipped is False
        engine.solve_sync()

        # Crossing flip toggle
        assert engine.toggle_crossing_flip(0) is True
        assert 0 in engine.flipped_crossings
        assert engine.toggle_crossing_flip(0) is False
        assert 0 not in engine.flipped_crossings

        view.canvas.set_tool_mode(TOOL_PAN)
        wheel_ev = QWheelEvent(
            QPointF(100, 100),
            QPointF(100, 100),
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        view.canvas.wheelEvent(wheel_ev)
        view.canvas.set_layer_visibility(image=False, mask=False, centerline=False, fitted=False)
        view.canvas.set_layer_visibility(image=True, mask=True, centerline=True, fitted=True)
        view.canvas.set_brush_radius(10)

        # Dirty state & prompt_save_dialog cancel / save / discard handling
        engine.set_dirty(True)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Cancel
        )
        assert view.prompt_save_dialog() is False

        monkeypatch.setattr(
            QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Save
        )
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(out_track), ""))
        assert view.prompt_save_dialog() is True

        engine.set_dirty(True)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Discard
        )
        assert view.prompt_save_dialog() is True
        assert view.is_dirty() is False

        # Track mode & flow direction dock controls sync to engine
        assert engine.track_mode == "analog"
        assert engine.flow_direction == "forward"
        view.dock.track_mode_combo.setCurrentIndex(1)
        view.dock.flow_direction_combo.setCurrentIndex(1)
        assert engine.track_mode == "digital"
        assert engine.flow_direction == "reverse"

        # Dashboard summary card click emits active_module_changed
        switched: list[str] = []
        bus.active_module_changed.connect(switched.append)
        card = TracerSummaryCard(import_count=1, event_bus=bus)
        qtbot.addWidget(card)
        card.findChild(type(view.dock.btn_extract), "btn_open_tracer").click()
        assert switched == ["tracer"]
    finally:
        engine.teardown()
        db_manager.close_all()
        paths.set_runtime_root(None)


def test_engine_memory_array_and_error_guards(tmp_path: Path) -> None:
    """TracerEngine handles in-memory arrays and raises clean errors when unready."""
    eng = TracerEngine()
    with pytest.raises(RuntimeError, match="No image loaded"):
        eng.extract_sync()
    with pytest.raises(RuntimeError, match="Extract a track centerline"):
        eng.solve_sync()
    with pytest.raises(RuntimeError, match="No fitted track"):
        eng.save_track(tmp_path / "x.json")
    with pytest.raises(RuntimeError, match="No Bill of Materials"):
        eng.export_bom(tmp_path / "x.csv")

    w, h = eng.load_image_array(_make_oval_image(width=320, height=200), label="mem.png")
    assert (w, h) == (320, 200)
    eng.set_perspective_quad(
        PerspectiveQuad(corners=((5.0, 5.0), (315.0, 5.0), (315.0, 195.0), (5.0, 195.0)))
    )
    eng.set_perspective_quad(None)
    ext = eng.extract_sync()
    assert len(ext.centerline_mm) >= 16
    eng.update_centerline_px(ext.centerline_px)
    res = eng.solve_sync()
    assert res.success is True
    assert eng.max_gap_mm > 0.0
    assert eng.beam_width >= 4
    eng.set_track_mode("digital")
    eng.set_flow_direction("reverse")
    assert eng.track_mode == "digital"
    assert eng.flow_direction == "reverse"
    saved = eng.save_track(tmp_path / "digital_reverse.json")
    import json

    saved_doc = json.loads(saved.read_text(encoding="utf-8"))
    assert saved_doc["metadata"]["track_mode"] == "digital"
    assert saved_doc["metadata"]["flow_direction"] == "reverse"
    eng.set_track_mode("invalid")
    eng.set_flow_direction("invalid")
    assert eng.track_mode == "analog"
    assert eng.flow_direction == "forward"
    eng.teardown()


def test_brush_and_eraser_shift_ctrl_straight_lines(qtbot) -> None:
    """Brush and Eraser support Shift+Click straight lines, live previews, and Ctrl 15° snap."""
    import math

    # Unit check on 15° angle snapping helper
    sx, sy = snap_point_to_angle_step(0.0, 0.0, 100.0, 12.0, 15.0)
    assert abs(math.degrees(math.atan2(sy, sx)) - 0.0) < 1e-6
    sx2, sy2 = snap_point_to_angle_step(0.0, 0.0, 100.0, 30.0, 15.0)
    assert abs(math.degrees(math.atan2(sy2, sx2)) - 15.0) < 1e-6

    engine = TracerEngine()
    view = TracerView(engine=engine)
    qtbot.addWidget(view)
    view.resize(400, 300)
    view.show()

    engine.load_image_array(_make_oval_image(width=320, height=200), label="line.png")
    view.canvas.set_background_image(engine.raw_bgr)
    view.canvas.set_brush_radius(6)

    def _scene_mouse(
        ev_type: QEvent.Type,
        sx_pt: float,
        sy_pt: float,
        btn: Qt.MouseButton,
        mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    ) -> QMouseEvent:
        vp = view.canvas.mapFromScene(QPointF(sx_pt, sy_pt))
        buttons = btn if ev_type != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
        return QMouseEvent(ev_type, QPointF(vp), btn, buttons, mods)

    try:
        # Brush: click anchor at (40, 100), Shift+Ctrl hover preview, then Shift+Ctrl+Click
        view.canvas.set_tool_mode(TOOL_BRUSH)
        view.canvas.mousePressEvent(
            _scene_mouse(QEvent.Type.MouseButtonPress, 40.0, 100.0, Qt.MouseButton.LeftButton)
        )
        view.canvas.mouseReleaseEvent(
            _scene_mouse(QEvent.Type.MouseButtonRelease, 40.0, 100.0, Qt.MouseButton.LeftButton)
        )

        # Hover with Shift+Ctrl at ~5° angle -> snaps to 0° (horizontal line y=100)
        shift_ctrl = Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
        view.canvas.mouseMoveEvent(
            _scene_mouse(QEvent.Type.MouseMove, 140.0, 108.0, Qt.MouseButton.NoButton, shift_ctrl)
        )
        assert view.canvas._brush_preview_band is not None
        assert view.canvas._brush_preview_band.isVisible() is True
        assert view.canvas._brush_preview_center is not None
        assert view.canvas._brush_preview_center.isVisible() is True
        assert abs(view.canvas._brush_preview_center.line().y2() - 100.0) < 1.5

        # Key release Shift hides preview immediately
        view.canvas.keyReleaseEvent(
            QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier)
        )
        assert view.canvas._brush_preview_band.isVisible() is False

        # Key press Shift+Ctrl restores preview
        view.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Shift, shift_ctrl))
        assert view.canvas._brush_preview_band.isVisible() is True

        # Shift+Ctrl+Click draws straight horizontal brush line from (40, 100) to (~140, 100)
        view.canvas.mousePressEvent(
            _scene_mouse(
                QEvent.Type.MouseButtonPress,
                140.0,
                108.0,
                Qt.MouseButton.LeftButton,
                shift_ctrl,
            )
        )
        assert view.canvas._display_mask is not None
        assert int(view.canvas._display_mask[100, 90]) == 255
        assert engine._add_mask is not None
        assert int(engine._add_mask[100, 90]) == 255

        # Eraser: click anchor at (40, 100), then Shift+Click to (140, 100) erases the line
        view.canvas.set_tool_mode(TOOL_ERASER)
        view.canvas.mousePressEvent(
            _scene_mouse(QEvent.Type.MouseButtonPress, 40.0, 100.0, Qt.MouseButton.LeftButton)
        )
        view.canvas.mouseReleaseEvent(
            _scene_mouse(QEvent.Type.MouseButtonRelease, 40.0, 100.0, Qt.MouseButton.LeftButton)
        )
        view.canvas.mousePressEvent(
            _scene_mouse(
                QEvent.Type.MouseButtonPress,
                140.0,
                100.0,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.ShiftModifier,
            )
        )
        assert int(view.canvas._display_mask[100, 90]) == 0
        assert engine._erase_mask is not None
        assert int(engine._erase_mask[100, 90]) == 255
    finally:
        engine.teardown()


def test_ruler_snap_hover_select_delete_and_visibility(qtbot) -> None:
    """Ruler supports Ctrl 15° snap, hovering distance, select/Delete, Clear Ruler, and hiding."""
    engine = TracerEngine()
    view = TracerView(engine=engine)
    qtbot.addWidget(view)
    view.resize(400, 300)
    view.show()

    engine.load_image_array(_make_oval_image(width=320, height=200), label="ruler.png")
    view.canvas.set_background_image(engine.raw_bgr)
    engine.extract_sync()

    def _scene_mouse(
        ev_type: QEvent.Type,
        sx_pt: float,
        sy_pt: float,
        btn: Qt.MouseButton,
        mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    ) -> QMouseEvent:
        vp = view.canvas.mapFromScene(QPointF(sx_pt, sy_pt))
        buttons = btn if ev_type != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
        return QMouseEvent(ev_type, QPointF(vp), btn, buttons, mods)

    try:
        # Ruler Length row is hidden when Auto Track Width is active
        assert view.dock.lbl_ruler_length.isHidden() is True
        assert view.dock.ruler_row_widget.isHidden() is True
        assert view.action_clear_ruler.isEnabled() is False

        # Switching Calibration dropdown to Reference Ruler reveals Ruler Length row
        idx_ruler = view.dock.cal_mode_combo.findData("ruler")
        view.dock.cal_mode_combo.setCurrentIndex(idx_ruler)
        assert view.dock.lbl_ruler_length.isHidden() is False
        assert view.dock.ruler_row_widget.isHidden() is False

        # Switching back to Auto Track Width hides Ruler Length row
        idx_auto = view.dock.cal_mode_combo.findData("auto_width")
        view.dock.cal_mode_combo.setCurrentIndex(idx_auto)
        assert view.dock.lbl_ruler_length.isHidden() is True
        assert view.dock.ruler_row_widget.isHidden() is True

        # Draw a ruler with Ctrl held (~4° off horizontal -> snaps to 0°)
        view.canvas.set_tool_mode(TOOL_RULER)
        view.canvas.mousePressEvent(
            _scene_mouse(QEvent.Type.MouseButtonPress, 50.0, 80.0, Qt.MouseButton.LeftButton)
        )
        view.canvas.mouseMoveEvent(
            _scene_mouse(
                QEvent.Type.MouseMove,
                150.0,
                87.0,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.ControlModifier,
            )
        )
        view.canvas.mouseReleaseEvent(
            _scene_mouse(
                QEvent.Type.MouseButtonRelease,
                150.0,
                87.0,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.ControlModifier,
            )
        )

        assert view.canvas.has_ruler is True
        assert view.canvas.ruler_selected is True
        assert view.action_clear_ruler.isEnabled() is True
        assert view.dock.lbl_ruler_length.isHidden() is False
        assert engine.calibration.ruler_p1 is not None
        assert engine.calibration.ruler_p2 is not None
        # Snapped horizontally (y2 == y1 == 80)
        assert abs(engine.calibration.ruler_p2[1] - engine.calibration.ruler_p1[1]) < 2.0

        # Adjusting Ruler Length spinbox updates extracted mm_per_px live
        old_scale = engine.extracted.mm_per_px
        view.dock.ruler_len_spin.setValue(500.0)
        assert engine.extracted.mm_per_px != old_scale

        # Switch to Pan, click away to deselect, click on ruler to re-select, press Delete
        view.canvas.set_tool_mode(TOOL_PAN)
        view.canvas.mousePressEvent(
            _scene_mouse(QEvent.Type.MouseButtonPress, 10.0, 10.0, Qt.MouseButton.LeftButton)
        )
        assert view.canvas.ruler_selected is False
        view.canvas.mousePressEvent(
            _scene_mouse(QEvent.Type.MouseButtonPress, 100.0, 80.0, Qt.MouseButton.LeftButton)
        )
        assert view.canvas.ruler_selected is True
        view.canvas.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
        )
        assert view.canvas.has_ruler is False
        assert view.action_clear_ruler.isEnabled() is False
        assert engine.calibration.ruler_p1 is None

        # Draw again and clear via toolbar/menu Clear Ruler action
        view.canvas.set_tool_mode(TOOL_RULER)
        view.canvas.mousePressEvent(
            _scene_mouse(QEvent.Type.MouseButtonPress, 40.0, 60.0, Qt.MouseButton.LeftButton)
        )
        view.canvas.mouseReleaseEvent(
            _scene_mouse(QEvent.Type.MouseButtonRelease, 120.0, 60.0, Qt.MouseButton.LeftButton)
        )
        assert view.canvas.has_ruler is True
        view.action_clear_ruler.trigger()
        assert view.canvas.has_ruler is False
        assert view.action_clear_ruler.isEnabled() is False
    finally:
        engine.teardown()
