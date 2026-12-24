from itertools import product
import os
import av
import napari
import numpy as np
from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QInputDialog,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSpinBox,
)


FORMATS = [
    ("MP4 — H.264 (libx264)", ".mp4", "MP4 Video (*.mp4)", "libx264", "yuv420p", True),
    ("AVI — Motion JPEG (mjpeg)", ".avi", "AVI Video (*.avi)", "mjpeg", "yuvj420p", True),
    ("AVI — Uncompressed (rawvideo)", ".avi", "AVI Video (*.avi)", "rawvideo", "bgr24", False),
    ("AVI — MPEG-4 (mpeg4)", ".avi", "AVI Video (*.avi)", "mpeg4", "yuv420p", True),
]


class VideoSettingsDialog(QDialog):
    def __init__(self, parent=None, title_suffix=""):
        super().__init__(parent)
        self.setWindowTitle(f"Video Export Settings{title_suffix}")

        layout = QFormLayout(self)

        self.format_combo = QComboBox()
        self.format_combo.addItems([f[0] for f in FORMATS])

        self.fps_spin = QSpinBox()
        self.fps_spin.setRange(1, 240)
        self.fps_spin.setValue(15)

        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(2, 31)
        self.quality_spin.setValue(5)
        self.quality_spin.setToolTip(
            "Lower = higher quality / larger file (2 = best, 31 = smallest)"
        )
        self.quality_spin.setEnabled(False)  # Disabled initially (MP4 is default)

        layout.addRow("Format / Codec:", self.format_combo)
        layout.addRow("FPS:", self.fps_spin)
        layout.addRow("JPEG Quality:", self.quality_spin)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

        self.format_combo.currentIndexChanged.connect(self._on_format_change)

    def _on_format_change(self, index):
        codec = FORMATS[index][3]
        self.quality_spin.setEnabled(codec == "mjpeg")

    def get_settings(self):
        return (
            self.format_combo.currentIndex(),
            self.fps_spin.value(),
            self.quality_spin.value(),
        )


def _ask_axis_range(parent, n_leading, nsteps, labels):
    selected_idx = 0
    if n_leading >= 2:
        total_all = int(np.prod(nsteps))
        choices = [
            f"All frames ({total_all} frames across {', '.join(labels)})",
            f"Current {labels[1]} only (step through {labels[0]}: {nsteps[0]} frames)",
            f"Current {labels[0]} only (step through {labels[1]}: {nsteps[1]} frames)",
        ]
        choice, ok = QInputDialog.getItem(
            parent,
            "Select Export Range",
            "Which frames do you want to export?",
            choices,
            0,
            False,
        )
        if not ok:
            return None
        selected_idx = choices.index(choice)
    return selected_idx


def _render_layer_plane_rgb_float(layer, leading_idx, n_leading):
    """Render a single 2D slice of an Image layer to float32 RGB in [0, 1]."""
    is_rgb = getattr(layer, "rgb", False)
    idx = leading_idx + (slice(None),) * (layer.data.ndim - n_leading)
    plane = np.asarray(layer.data[idx])

    if is_rgb:
        rgb = plane[..., :3].astype(np.float32)
        if rgb.dtype != np.uint8 and rgb.max() > 1.0:
            rgb = rgb / 255.0
        elif plane.dtype == np.uint8:
            rgb = rgb / 255.0
        return np.clip(rgb, 0.0, 1.0)
    else:
        cmin, cmax = layer.contrast_limits
        norm = np.clip((plane - cmin) / max(cmax - cmin, 1e-12), 0.0, 1.0)
        rgba = layer.colormap.map(norm.ravel()).reshape(*plane.shape, 4)
        return rgba[..., :3].astype(np.float32)


def _export_single_layer_raw(
    layer, save_path, viewer, selected_idx, codec, pix_fmt, needs_even, fps, jpeg_quality, progress, start_val
):
    is_rgb = getattr(layer, "rgb", False)
    n_leading = layer.data.ndim - (3 if is_rgb else 2)
    step = list(viewer.dims.current_step)

    axis_ranges = []
    for ax in range(n_leading):
        if selected_idx == 0:
            axis_ranges.append(range(layer.data.shape[ax]))
        elif selected_idx == 1 and ax == 0:
            axis_ranges.append(range(layer.data.shape[0]))
        elif selected_idx == 2 and ax == 1:
            axis_ranges.append(range(layer.data.shape[1]))
        else:
            axis_ranges.append([step[ax]])

    frame_indices = list(product(*axis_ranges))

    if is_rgb:
        orig_h, orig_w = layer.data.shape[-3], layer.data.shape[-2]
    else:
        orig_h, orig_w = layer.data.shape[-2], layer.data.shape[-1]

    pad_h = (orig_h % 2) if needs_even else 0
    pad_w = (orig_w % 2) if needs_even else 0
    out_h, out_w = orig_h + pad_h, orig_w + pad_w

    container = av.open(save_path, mode="w")
    canceled = False
    try:
        stream = container.add_stream(codec, rate=fps)
        stream.cctx.width = out_w
        stream.cctx.height = out_h
        stream.cctx.pix_fmt = pix_fmt

        if codec == "mjpeg":
            stream.cctx.qmin = jpeg_quality
            stream.cctx.qmax = jpeg_quality

        for i, leading_idx in enumerate(frame_indices):
            if progress.wasCanceled():
                canceled = True
                break

            rgb_f = _render_layer_plane_rgb_float(layer, leading_idx, n_leading)
            rgb_uint8 = (np.clip(rgb_f, 0.0, 1.0) * 255).astype(np.uint8)

            if pad_h or pad_w:
                rgb_uint8 = np.pad(
                    rgb_uint8, ((0, pad_h), (0, pad_w), (0, 0)), mode="edge"
                )

            rgb_uint8 = np.ascontiguousarray(rgb_uint8)
            frame = av.VideoFrame.from_ndarray(rgb_uint8, format="rgb24")
            for packet in stream.encode(frame):
                container.mux(packet)

            progress.setValue(start_val + i + 1)
            QApplication.processEvents()

        if not canceled:
            for packet in stream.encode():
                container.mux(packet)
            print(
                f"Saved {len(frame_indices)} frames ({codec}) at {out_w}x{out_h} to: {save_path}"
            )
    finally:
        container.close()

    return canceled, start_val + len(frame_indices)


def _export_composite_raw(
    selected_layers, save_path, viewer, selected_idx, codec, pix_fmt, needs_even, fps, jpeg_quality, progress
):
    """Composite selected Image layers directly at their native (H, W) resolution."""
    # Sort layers in Napari's bottom-to-top rendering order
    selected_set = set(selected_layers)
    ordered_layers = [lyr for lyr in viewer.layers if lyr in selected_set]

    ref = ordered_layers[0]
    ref_is_rgb = getattr(ref, "rgb", False)
    n_leading = ref.data.ndim - (3 if ref_is_rgb else 2)
    step = list(viewer.dims.current_step)

    if ref_is_rgb:
        orig_h, orig_w = ref.data.shape[-3], ref.data.shape[-2]
    else:
        orig_h, orig_w = ref.data.shape[-2], ref.data.shape[-1]

    pad_h = (orig_h % 2) if needs_even else 0
    pad_w = (orig_w % 2) if needs_even else 0
    out_h, out_w = orig_h + pad_h, orig_w + pad_w

    axis_ranges = []
    for ax in range(n_leading):
        if selected_idx == 0:
            axis_ranges.append(range(ref.data.shape[ax]))
        elif selected_idx == 1 and ax == 0:
            axis_ranges.append(range(ref.data.shape[0]))
        elif selected_idx == 2 and ax == 1:
            axis_ranges.append(range(ref.data.shape[1]))
        else:
            axis_ranges.append([step[ax]])

    frame_indices = list(product(*axis_ranges))

    container = av.open(save_path, mode="w")
    try:
        stream = container.add_stream(codec, rate=fps)
        stream.cctx.width = out_w
        stream.cctx.height = out_h
        stream.cctx.pix_fmt = pix_fmt
        if codec == "mjpeg":
            stream.cctx.qmin = jpeg_quality
            stream.cctx.qmax = jpeg_quality

        canceled = False
        for i, leading_idx in enumerate(frame_indices):
            if progress.wasCanceled():
                canceled = True
                break

            comp = np.zeros((orig_h, orig_w, 3), dtype=np.float32)

            for lyr in ordered_layers:
                lyr_is_rgb = getattr(lyr, "rgb", False)
                lyr_n_lead = lyr.data.ndim - (3 if lyr_is_rgb else 2)
                # Clamp index in case a layer has a smaller axis size
                clamped_idx = tuple(
                    min(leading_idx[ax], lyr.data.shape[ax] - 1)
                    for ax in range(lyr_n_lead)
                )
                rgb = _render_layer_plane_rgb_float(lyr, clamped_idx, lyr_n_lead)
                alpha = float(getattr(lyr, "opacity", 1.0))
                blending = str(getattr(lyr, "blending", "translucent"))

                if blending == "additive":
                    comp = comp + rgb * alpha
                else:
                    # Standard alpha-over blending (translucent / opaque)
                    comp = comp * (1.0 - alpha) + rgb * alpha

            rgb_uint8 = (np.clip(comp, 0.0, 1.0) * 255).astype(np.uint8)

            if pad_h or pad_w:
                rgb_uint8 = np.pad(
                    rgb_uint8, ((0, pad_h), (0, pad_w), (0, 0)), mode="edge"
                )

            rgb_uint8 = np.ascontiguousarray(rgb_uint8)
            frame = av.VideoFrame.from_ndarray(rgb_uint8, format="rgb24")
            for packet in stream.encode(frame):
                container.mux(packet)

            progress.setValue(i + 1)
            QApplication.processEvents()

        if canceled:
            print("Export canceled.")
        else:
            for packet in stream.encode():
                container.mux(packet)
            print(
                f"Saved {len(frame_indices)} frames ({codec}) at {out_w}x{out_h} to: {save_path}"
            )
    finally:
        container.close()


def export_selected_as_video(trigger_btn=None):
    viewer = napari.current_viewer()
    if viewer is None:
        return

    parent = viewer.window._qt_window
    selected_layers = list(viewer.layers.selection)

    if not selected_layers:
        QMessageBox.warning(
            parent,
            "No Layers Selected",
            "Please select one or more layers to export.",
        )
        return

    # 1. If multiple layers are selected, ask Composite vs Individual
    export_mode = "individual"
    if len(selected_layers) > 1:
        msg = QMessageBox(parent)
        msg.setWindowTitle("Multiple Layers Selected")
        msg.setIcon(QMessageBox.Question)
        msg.setText(
            f"You have {len(selected_layers)} layers selected.\n"
            "How would you like to export them?"
        )
        btn_composite = msg.addButton("Single Composite Video", QMessageBox.AcceptRole)
        btn_individual = msg.addButton("Individual Videos", QMessageBox.AcceptRole)
        msg.addButton(QMessageBox.Cancel)
        msg.exec_()

        clicked = msg.clickedButton()
        if clicked == btn_composite:
            export_mode = "composite"
        elif clicked == btn_individual:
            export_mode = "individual"
        else:
            return

    # 2. Validate layers (both native-resolution modes operate on Image layers)
    valid_layers = [
        lyr
        for lyr in selected_layers
        if isinstance(lyr, napari.layers.Image)
        and (lyr.data.ndim - (3 if getattr(lyr, "rgb", False) else 2)) >= 1
    ]
    if not valid_layers:
        QMessageBox.warning(
            parent,
            "No Valid Layers",
            "Native-resolution export supports 3D/ND Image layers only.",
        )
        return

    if export_mode == "composite":
        shapes_2d = set()
        for lyr in valid_layers:
            is_rgb = getattr(lyr, "rgb", False)
            h, w = (lyr.data.shape[-3], lyr.data.shape[-2]) if is_rgb else (lyr.data.shape[-2], lyr.data.shape[-1])
            shapes_2d.add((h, w))
        if len(shapes_2d) > 1:
            QMessageBox.warning(
                parent,
                "Mismatched Dimensions",
                f"Selected layers have different H×W dimensions: {sorted(shapes_2d)}.\n"
                "Composite native-resolution export requires matching spatial shapes.",
            )
            return

    selected_layers = valid_layers
    ref = selected_layers[0]
    ref_n_leading = ref.data.ndim - (3 if getattr(ref, "rgb", False) else 2)
    labels = [
        viewer.dims.axis_labels[i] if i < len(viewer.dims.axis_labels) else f"Axis {i}"
        for i in range(ref_n_leading)
    ]
    selected_idx = _ask_axis_range(
        parent, ref_n_leading, ref.data.shape[:ref_n_leading], labels
    )
    if selected_idx is None:
        return

    if export_mode == "composite":
        title_suffix = f" (Composite: {len(selected_layers)} layers)"
    else:
        title_suffix = (
            f" ({len(selected_layers)} layer{'s' if len(selected_layers) > 1 else ''})"
        )

    # 3. Ask for format, codec, FPS, and JPEG quality
    settings_dlg = VideoSettingsDialog(parent, title_suffix=title_suffix)
    if settings_dlg.exec_() != QDialog.Accepted:
        return
    fmt_idx, fps, jpeg_quality = settings_dlg.get_settings()
    _, ext, file_filter, codec, pix_fmt, needs_even = FORMATS[fmt_idx]
    label_ext = ext.upper().lstrip(".")

    # 4. Ask for save path / folder
    if export_mode == "composite" or len(selected_layers) == 1:
        default_name = (
            f"{selected_layers[0].name}{ext}"
            if len(selected_layers) == 1
            else f"composite_{len(selected_layers)}_layers{ext}"
        )
        save_path, _ = QFileDialog.getSaveFileName(
            parent, f"Save Video as {label_ext}", default_name, file_filter
        )
        if not save_path:
            return
        if not save_path.lower().endswith(ext):
            save_path += ext
        output_paths = [save_path]
    else:
        out_dir = QFileDialog.getExistingDirectory(
            parent, "Select Output Folder for Individual Videos"
        )
        if not out_dir:
            return
        output_paths = [
            os.path.join(out_dir, f"{lyr.name}{ext}") for lyr in selected_layers
        ]

    # 5. Compute total frames for progress dialog
    if export_mode == "composite":
        if selected_idx == 0:
            total_frames = int(np.prod(ref.data.shape[:ref_n_leading]))
        elif selected_idx == 1:
            total_frames = int(ref.data.shape[0])
        else:
            total_frames = int(ref.data.shape[1])
    else:
        total_frames = 0
        for lyr in selected_layers:
            n_lead = lyr.data.ndim - (3 if getattr(lyr, "rgb", False) else 2)
            if selected_idx == 0:
                total_frames += int(np.prod(lyr.data.shape[:n_lead]))
            elif selected_idx == 1 and n_lead >= 1:
                total_frames += lyr.data.shape[0]
            elif selected_idx == 2 and n_lead >= 2:
                total_frames += lyr.data.shape[1]
            else:
                total_frames += 1

    progress = QProgressDialog(
        f"Exporting {label_ext}...", "Cancel", 0, total_frames, parent
    )
    progress.setWindowTitle(f"{label_ext} Export")
    progress.setWindowFlags(Qt.Tool | Qt.WindowStaysOnTopHint)
    progress.setMinimumDuration(0)

    if trigger_btn is not None:
        trigger_btn.setEnabled(False)

    try:
        if export_mode == "composite":
            progress.setLabelText("Exporting composite video...")
            _export_composite_raw(
                selected_layers,
                output_paths[0],
                viewer,
                selected_idx,
                codec,
                pix_fmt,
                needs_even,
                fps,
                jpeg_quality,
                progress,
            )
        else:
            current_progress = 0
            for lyr, save_path in zip(selected_layers, output_paths):
                progress.setLabelText(f"Exporting {lyr.name}...")
                canceled, current_progress = _export_single_layer_raw(
                    lyr,
                    save_path,
                    viewer,
                    selected_idx,
                    codec,
                    pix_fmt,
                    needs_even,
                    fps,
                    jpeg_quality,
                    progress,
                    current_progress,
                )
                if canceled:
                    print("Export canceled.")
                    break
    finally:
        progress.close()
        if trigger_btn is not None:
            trigger_btn.setEnabled(True)


viewer = napari.current_viewer()
if viewer is not None:
    btn = QPushButton("Export Selected as Video...")
    btn.clicked.connect(lambda: export_selected_as_video(trigger_btn=btn))
    viewer.window.add_dock_widget(btn, name="Video Export", area="right")