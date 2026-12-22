import os
import re
import struct
from enum import Enum
from pathlib import Path
import dask
import dask.array as da
import h5py
from magicgui import magicgui
from magicgui.widgets import Container, PushButton
import napari
from natsort import natsorted
import numpy as np
from qtpy.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QLabel,
    QMessageBox,
    QSpinBox,
)
import tifffile


VIDEO_EXTS = (".avi", ".mov", ".mp4")


class DataFormat(Enum):
    AUTO = "Auto-detect ('Slice' = Time-series)"
    Z_STACK = "Each AVI is a single TIME POINT (Z-stack)"
    TIME_SERIES = "Each AVI is a single SLICE over TIME"


# =====================================================================
# 1. PERKIN-ELMER AVI READER (DIRECT RIFF PARSER)
# =====================================================================
def read_pe_avi_direct(filepath: str) -> np.ndarray:
    """
    Pure-Python RIFF AVI reader modeled after ImageJ's AVI_Reader.
    Reads raw uncompressed frame payloads directly from '00db'/'00dc' chunks.
    """
    with open(filepath, "rb") as f:
        data = f.read()

    if data[:4] != b"RIFF" or data[8:12] != b"AVI ":
        raise ValueError(f"Not a valid RIFF AVI file: {filepath}")

    width = height = bit_count = 0
    flip_vertical = False
    frame_slices = []

    pos = 12
    end = len(data)

    while pos + 8 <= end:
        chunk_id = data[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", data, pos + 4)[0]
        chunk_data_start = pos + 8

        if chunk_id == b"LIST":
            pos += 12
            continue

        if chunk_id == b"strf" and chunk_size >= 40 and width == 0:
            (
                _bi_size,
                bi_width,
                bi_height,
                _bi_planes,
                bi_bit_count,
                _bi_compression,
                _bi_size_image,
            ) = struct.unpack_from("<IiiHH4sI", data, chunk_data_start)
            width = abs(bi_width)
            height = abs(bi_height)
            bit_count = bi_bit_count
            flip_vertical = bi_height > 0

        elif chunk_id in (b"00db", b"00dc") and chunk_size > 0:
            frame_slices.append((chunk_data_start, chunk_size))

        pos += 8 + chunk_size + (chunk_size % 2)

    if not frame_slices or width == 0 or height == 0:
        raise RuntimeError(f"Could not locate raw frames in {filepath}")

    first_chunk_bytes = frame_slices[0][1]
    pixels_per_frame = width * height

    if first_chunk_bytes == pixels_per_frame * 2 or bit_count == 16:
        dtype = np.uint16
        channels = 1
    elif first_chunk_bytes == pixels_per_frame * 3 or bit_count == 24:
        dtype = np.uint8
        channels = 3
    elif first_chunk_bytes == pixels_per_frame * 4 or bit_count == 32:
        dtype = np.uint8
        channels = 4
    else:
        dtype = np.uint8
        channels = 1

    bytes_per_pixel = np.dtype(dtype).itemsize * channels
    row_stride = ((width * bytes_per_pixel + 3) // 4) * 4

    frames = []
    for start, size in frame_slices:
        raw = np.frombuffer(data, dtype=np.uint8, count=size, offset=start)
        if size == height * row_stride:
            raw = raw.reshape((height, row_stride))[:, : width * bytes_per_pixel]
        arr = raw.view(dtype)

        if channels > 1:
            arr = arr.reshape((height, width, channels))[..., :3].max(axis=-1)
        else:
            arr = arr.reshape((height, width))

        if flip_vertical:
            arr = arr[::-1, :]

        frames.append(arr)

    return np.stack(frames, axis=0)


def build_lazy_avi_hyperstack(
    avi_paths: list[str],
    total_channels: int,
    stacks_are_z_slices: bool,
) -> tuple[da.Array, np.ndarray]:
    """Constructs a lazy 5D Dask array (T, C, Z, Y, X) from AVI files."""
    sample = read_pe_avi_direct(avi_paths[0])
    frames_per_avi, height, width = sample.shape
    dtype = sample.dtype

    lazy_reader = dask.delayed(read_pe_avi_direct)
    delayed_stacks = [
        da.from_delayed(
            lazy_reader(path),
            shape=(frames_per_avi, height, width),
            dtype=dtype,
        )
        for path in avi_paths
    ]

    stacked = da.stack(delayed_stacks, axis=0)

    if stacks_are_z_slices:
        z_planes = frames_per_avi
        time_points = len(avi_paths) // total_channels
        hyperstack = stacked.reshape(
            (total_channels, time_points, z_planes, height, width)
        )
        hyperstack = da.transpose(hyperstack, (1, 0, 2, 3, 4))
    else:
        time_points = frames_per_avi
        z_planes = len(avi_paths) // total_channels
        hyperstack = stacked.reshape(
            (total_channels, z_planes, time_points, height, width)
        )
        hyperstack = da.transpose(hyperstack, (2, 0, 1, 3, 4))

    return hyperstack, sample


def load_avis_into_viewer(
    viewer: napari.Viewer,
    directory: Path,
    data_format: DataFormat,
):
    """Loads Perkin-Elmer AVIs from the selected directory into napari."""
    if not directory or not directory.exists():
        napari.utils.notifications.show_error("Selected directory does not exist.")
        return

    input_dir = directory if directory.is_dir() else directory.parent

    avi_files = natsorted(
        [f for f in os.listdir(input_dir) if f.lower().endswith(".avi")]
    )
    if not avi_files:
        napari.utils.notifications.show_error("No AVI files found in that directory.")
        return

    avi_paths = [os.path.join(input_dir, f) for f in avi_files]

    wavelength_tags = [
        "WavelengthA",
        "WavelengthB",
        "WavelengthC",
        "WavelengthD",
        "WavelengthE",
        "WavelengthF",
    ]
    detected_wavelengths = [
        tag for tag in wavelength_tags if any(tag in f for f in avi_files)
    ]
    total_channels = max(1, len(detected_wavelengths))

    if data_format == DataFormat.AUTO:
        stacks_are_z_slices = "Slice" not in avi_files[0]
    else:
        stacks_are_z_slices = data_format == DataFormat.Z_STACK

    try:
        lazy_hyperstack, sample = build_lazy_avi_hyperstack(
            avi_paths=avi_paths,
            total_channels=total_channels,
            stacks_are_z_slices=stacks_are_z_slices,
        )
    except Exception as err:
        napari.utils.notifications.show_error(f"AVI parsing error: {err}")
        return

    s_min = float(np.percentile(sample, 0.5))
    s_max = float(np.percentile(sample, 99.9))
    if s_max <= s_min:
        s_max = float(sample.max()) if sample.max() > s_min else s_min + 1.0

    channel_names = detected_wavelengths if detected_wavelengths else ["Channel 1"]
    colormaps = ["green", "red", "blue", "magenta", "cyan", "yellow"][:total_channels]

    viewer.add_image(
        lazy_hyperstack,
        channel_axis=1,
        name=channel_names,
        colormap=colormaps,
        contrast_limits=[s_min, s_max],
    )
    viewer.dims.axis_labels = ("T", "Z", "Y", "X")

    napari.utils.notifications.show_info(
        f"Loaded AVIs {lazy_hyperstack.shape} | dtype={sample.dtype}, range=[{sample.min()}, {sample.max()}]"
    )


# =====================================================================
# 2. PERKIN-ELMER TIFF + .TIM METADATA PARSER
# =====================================================================
def parse_pe_tim_metadata(input_dir: Path, tiff_files: list[str]) -> dict:
    """
    Parses Perkin-Elmer UltraView .tim metadata file to extract focal planes (Z),
    channels (A..E from row entries), timepoints (T), and pixel sizes.
    """
    tim_files = sorted(input_dir.glob("*.tim")) + sorted(input_dir.glob("*.TIM"))
    if not tim_files:
        raise FileNotFoundError("No .tim metadata file found in the selected directory.")

    tim_text = tim_files[0].read_text(errors="ignore")
    tokens = tim_text.split()
    if len(tokens) < 10:
        raise ValueError(f"Unexpected .tim format in {tim_files[0].name}")

    wavelengths_x_timepoints = int(tokens[0])
    z_planes = max(1, int(tokens[3]))

    try:
        pixel_size_y = float(tokens[6])
        pixel_size_x = float(tokens[7])
    except ValueError:
        pixel_size_y, pixel_size_x = 1.0, 1.0

    valid_wavelengths = ("A", "B", "C", "D", "E")
    body_tokens = set(tokens[10:])
    detected_letters = [w for w in valid_wavelengths if w in body_tokens]

    if not detected_letters:
        detected_letters = [
            w
            for w in valid_wavelengths
            if any(re.search(rf"(Wavelength{w}|_w{w}|_c{w})", f, re.I) for f in tiff_files)
        ]

    total_channels = max(1, len(detected_letters))
    channel_names = (
        [f"Wavelength {w}" for w in detected_letters]
        if detected_letters
        else ["Channel 1"]
    )
    time_points = max(1, wavelengths_x_timepoints // total_channels)

    return {
        "tim_name": tim_files[0].name,
        "z_planes": z_planes,
        "total_channels": total_channels,
        "channel_names": channel_names,
        "time_points": time_points,
        "scale_yx": (
            pixel_size_y if pixel_size_y > 0 else 1.0,
            pixel_size_x if pixel_size_x > 0 else 1.0,
        ),
    }


def read_single_tiff(filepath: str) -> np.ndarray:
    """Reads a single TIFF file (2D plane or 3D Z-stack)."""
    arr = tifffile.imread(filepath)
    if arr.ndim == 3 and arr.shape[-1] in (3, 4):
        arr = arr[..., :3].max(axis=-1)
    return arr


def load_tiffs_into_viewer(viewer: napari.Viewer, directory: Path):
    """Lazily loads Perkin-Elmer TIFFs using .tim metadata for Z planes and channels."""
    if not directory or not directory.exists():
        napari.utils.notifications.show_error("Selected directory does not exist.")
        return

    input_dir = directory if directory.is_dir() else directory.parent

    tiff_files = natsorted(
        [f for f in os.listdir(input_dir) if f.lower().endswith((".tif", ".tiff"))]
    )
    if not tiff_files:
        napari.utils.notifications.show_error("No TIFF files found in that directory.")
        return

    try:
        meta = parse_pe_tim_metadata(input_dir, tiff_files)
    except Exception as err:
        napari.utils.notifications.show_error(f".tim metadata error: {err}")
        return

    z_planes = meta["z_planes"]
    total_channels = meta["total_channels"]
    channel_names = meta["channel_names"]
    time_points = meta["time_points"]
    scale_y, scale_x = meta["scale_yx"]

    tiff_paths = [os.path.join(input_dir, f) for f in tiff_files]
    sample = read_single_tiff(tiff_paths[0])
    dtype = sample.dtype

    lazy_reader = dask.delayed(read_single_tiff)
    delayed_planes = [
        da.from_delayed(lazy_reader(p), shape=sample.shape, dtype=dtype)
        for p in tiff_paths
    ]
    stacked = da.stack(delayed_planes, axis=0)

    try:
        if sample.ndim == 2:
            height, width = sample.shape
            expected = time_points * total_channels * z_planes
            if len(tiff_paths) != expected:
                time_points = len(tiff_paths) // (total_channels * z_planes)

            first_few = " ".join(tiff_files[: min(4, len(tiff_files))])
            if re.search(r"Wavelength[A-E]", first_few, re.I) and total_channels > 1:
                hyperstack = stacked.reshape(
                    (total_channels, time_points, z_planes, height, width)
                )
                hyperstack = da.transpose(hyperstack, (1, 0, 2, 3, 4))
            else:
                hyperstack = stacked.reshape(
                    (time_points, total_channels, z_planes, height, width)
                )
        elif sample.ndim == 3:
            _, height, width = sample.shape
            time_points = len(tiff_paths) // total_channels
            hyperstack = stacked.reshape(
                (time_points, total_channels, z_planes, height, width)
            )
        else:
            raise ValueError(f"Unsupported TIFF dimensions: {sample.shape}")
    except ValueError as err:
        napari.utils.notifications.show_error(
            f"Cannot reshape {len(tiff_paths)} TIFFs into T={time_points}, C={total_channels}, Z={z_planes}: {err}"
        )
        return

    s_min = float(np.percentile(sample, 0.5))
    s_max = float(np.percentile(sample, 99.9))
    if s_max <= s_min:
        s_max = float(sample.max()) if sample.max() > s_min else s_min + 1.0

    colormaps = ["green", "red", "blue", "magenta", "cyan"][:total_channels]

    viewer.add_image(
        hyperstack,
        channel_axis=1,
        name=channel_names,
        colormap=colormaps,
        scale=(1.0, scale_y, scale_x),
        contrast_limits=[s_min, s_max],
    )
    viewer.dims.axis_labels = ("T", "Z", "Y", "X")

    napari.utils.notifications.show_info(
        f"Loaded TIFFs ({meta['tim_name']}) -> T={time_points}, C={total_channels} ({', '.join(channel_names)}), Z={z_planes}"
    )


# =====================================================================
# 3. IMARIS (.IMS) LOADER
# =====================================================================
def load_ims_into_viewer(viewer: napari.Viewer, filepath: Path):
    """Reads ResolutionLevel 0 from an Imaris .ims file and adds channels to napari."""
    if not filepath.is_file():
        napari.utils.notifications.show_error("Please select a valid .ims file.")
        return

    f = h5py.File(filepath, "r")

    try:
        base_path = "DataSet/ResolutionLevel 0/TimePoint 0"
        if base_path not in f:
            napari.utils.notifications.show_error(
                f"Could not find {base_path} in file."
            )
            f.close()
            return

        tp0 = f[base_path]

        # Extract physical voxel spacing (scale)
        scale = [1.0, 1.0, 1.0]
        if "DataSetInfo/Image" in f:
            img_attrs = f["DataSetInfo/Image"].attrs
            try:
                ext_min = [
                    float(b"".join(img_attrs[f"ExtMin{i}"])) for i in range(3)
                ]
                ext_max = [
                    float(b"".join(img_attrs[f"ExtMax{i}"])) for i in range(3)
                ]
                dim_size = [
                    float(b"".join(img_attrs[dim])) for dim in ["X", "Y", "Z"]
                ]

                dx = (ext_max[0] - ext_min[0]) / dim_size[0]
                dy = (ext_max[1] - ext_min[1]) / dim_size[1]
                dz = (ext_max[2] - ext_min[2]) / dim_size[2]
                scale = [dz, dy, dx]
            except KeyError:
                pass

        colormaps = ["green", "magenta", "cyan", "yellow", "red", "blue"]

        channels = sorted(
            [k for k in tp0.keys() if k.startswith("Channel ")],
            key=lambda x: int(x.split(" ")[1]),
        )

        timepoints = sorted(
            [
                k
                for k in f["DataSet/ResolutionLevel 0"].keys()
                if k.startswith("TimePoint ")
            ],
            key=lambda x: int(x.split(" ")[1]),
        )

        for idx, ch_name in enumerate(channels):
            if len(timepoints) > 1:
                tp_arrays = [
                    da.from_array(
                        f[f"DataSet/ResolutionLevel 0/{tp}/{ch_name}/Data"],
                        chunks=f[
                            f"DataSet/ResolutionLevel 0/{tp}/{ch_name}/Data"
                        ].chunks
                        or "auto",
                    )
                    for tp in timepoints
                ]
                data = da.stack(tp_arrays, axis=0)
                layer_scale = [1.0] + scale
            else:
                dset = tp0[f"{ch_name}/Data"]
                data = da.from_array(dset, chunks=dset.chunks or "auto")
                layer_scale = scale

            display_name = f"{filepath.stem} - {ch_name}"
            if f"DataSetInfo/{ch_name}" in f:
                ch_attrs = f[f"DataSetInfo/{ch_name}"].attrs
                if "Name" in ch_attrs:
                    custom_name = (
                        b"".join(ch_attrs["Name"]).decode("utf-8").strip()
                    )
                    if custom_name:
                        display_name = f"{filepath.stem} - {custom_name}"

            viewer.add_image(
                data,
                name=display_name,
                scale=layer_scale,
                colormap=colormaps[idx % len(colormaps)],
                blending="additive",
            )

        napari.utils.notifications.show_info(
            f"Loaded {len(channels)} channel(s) at full resolution."
        )

    except Exception as e:
        f.close()
        napari.utils.notifications.show_error(f"Error loading .ims file: {e}")


# =====================================================================
# 4. 4D MOVIE & FOCAL PLANE SERIES HELPERS
# =====================================================================
def _find_and_parse_focal_planes(video_path: Path) -> int | None:
    """Looks for XXX.txt or XXX.info (case-insensitive) and parses line 2.
    Returns None if no sidecar file exists.
    """
    parent_dir = video_path.parent
    stem = video_path.stem
    target_names = {f"{stem}.txt".lower(), f"{stem}.info".lower()}

    sidecar = next(
        (
            p
            for p in parent_dir.iterdir()
            if p.is_file() and p.name.lower() in target_names
        ),
        None,
    )

    if sidecar is None:
        return None

    lines = sidecar.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 2:
        raise ValueError(
            f"Metadata file '{sidecar.name}' has fewer than 2 lines."
        )

    second_line = lines[1].strip()
    match = re.search(r"\d+", second_line)
    if not match:
        raise ValueError(
            f"Could not find an integer focal plane count on line 2 of "
            f"'{sidecar.name}': '{second_line}'"
        )

    return int(match.group())


def _parse_4d_format_file(format_path: Path) -> int:
    """Reads line 2 of '4D Format File' expecting 'FocalPlane\t<int>'."""
    lines = format_path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 2:
        raise ValueError(
            f"Format file '{format_path.name}' has fewer than 2 lines."
        )

    second_line = lines[1].strip()
    match = re.match(r"^FocalPlane\t+(\d+)$", second_line, flags=re.IGNORECASE)
    if not match:
        parts = lines[1].split("\t")
        if len(parts) >= 2 and parts[0].strip().lower() == "focalplane":
            num_match = re.search(r"\d+", parts[1])
            if num_match:
                return int(num_match.group())
        raise ValueError(
            f"Line 2 of '{format_path.name}' must be 'FocalPlane<TAB><integer>', "
            f"but found: '{lines[1]}'"
        )

    return int(match.group(1))


def _find_focal_plane_movie(folder: Path, plane_idx: int) -> Path:
    """Finds FocalPlane<N> with a supported video extension (case-insensitive)."""
    target_stem = f"focalplane{plane_idx}"
    for p in folder.iterdir():
        if (
            p.is_file()
            and p.stem.lower() == target_stem
            and p.suffix.lower() in VIDEO_EXTS
        ):
            return p
    raise FileNotFoundError(
        f"Could not find 'FocalPlane{plane_idx}' (.avi, .mov, or .mp4) in {folder}."
    )


def _prompt_focal_planes(
    total_slices: int, parent, message: str | None = None
) -> int | None:
    """Opens a dialog asking the user for the number of focal planes (Z)."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Stack to Hyperstack")
    layout = QFormLayout(dialog)

    if message:
        note = QLabel(message, dialog)
        note.setWordWrap(True)
        layout.addRow(note)

    z_spin = QSpinBox(dialog)
    z_spin.setRange(1, total_slices)
    z_spin.setValue(min(20, total_slices))

    layout.addRow("Focal Planes / Z-Slices (Z):", z_spin)

    buttons = QDialogButtonBox(
        QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)

    if dialog.exec_() != QDialog.Accepted:
        return None
    return z_spin.value()


def _reshape_to_hyperstack(
    viewer: napari.Viewer, layer: napari.layers.Image, z: int, parent
) -> bool:
    total_slices = layer.data.shape[0]
    if total_slices % z != 0:
        QMessageBox.warning(
            parent,
            "Dimension Mismatch",
            f"Layer '{layer.name}' has {total_slices} total slices, "
            f"which is not evenly divisible by Z ({z}).",
        )
        return False

    t = total_slices // z
    layer.data = layer.data.reshape(z, t, *layer.data.shape[1:])
    viewer.dims.axis_labels = ("Z", "T", "Y", "X")
    return True


# =====================================================================
# 5. DIALOGS & COMBINED FIVE-BUTTON WIDGET
# =====================================================================
@magicgui(
    call_button="Load AVIs",
    directory={"label": "AVI Directory", "mode": "d"},
    data_format={"label": "Data Structure"},
)
def avi_import_dialog(
    directory: Path = Path.home(),
    data_format: DataFormat = DataFormat.AUTO,
):
    viewer = napari.current_viewer()
    if viewer is not None:
        load_avis_into_viewer(viewer, directory, data_format)
    avi_import_dialog.close()


@magicgui(
    call_button="Load TIFFs",
    directory={"label": "TIFF + .tim Directory", "mode": "d"},
)
def tiff_import_dialog(
    directory: Path = Path.home(),
):
    viewer = napari.current_viewer()
    if viewer is not None:
        load_tiffs_into_viewer(viewer, directory)
    tiff_import_dialog.close()


def create_combined_importer_widget(viewer: napari.Viewer) -> Container:
    open_movie_btn = PushButton(text="Open 4d Movie...")
    open_4d_series_btn = PushButton(text="Open 4D Viewer...")
    open_avi_btn = PushButton(text="Import Perkin-Elmer AVIs...")
    open_tiff_btn = PushButton(text="Import Perkin-Elmer TIFFs...")
    open_ims_btn = PushButton(text="Import Imaris (.IMS) File...")

    @open_movie_btn.clicked.connect
    def _on_open_movie():
        parent = QApplication.activeWindow()
        file_str, _ = QFileDialog.getOpenFileName(
            parent,
            "Open Movie File",
            "",
            "Video Files (*.avi *.mov *.mp4 *.AVI *.MOV *.MP4);;All Files (*)",
        )
        if not file_str:
            return

        video_path = Path(file_str)

        try:
            z = _find_and_parse_focal_planes(video_path)
        except Exception as exc:
            QMessageBox.warning(parent, "Metadata Error", str(exc))
            return

        try:
            added_layers = viewer.open(str(video_path))
        except Exception as exc:
            QMessageBox.critical(
                parent,
                "Video Load Error",
                f"Failed to open '{video_path.name}'. Ensure a video reader plugin "
                f"(such as napari-video or imageio-ffmpeg) is installed.\n\nDetails: {exc}",
            )
            return

        image_layers = [
            l for l in added_layers if isinstance(l, napari.layers.Image)
        ]
        if not image_layers:
            QMessageBox.warning(
                parent, "Load Error", "No image data was loaded from the file."
            )
            return

        layer = image_layers[0]

        if z is None:
            z = _prompt_focal_planes(
                layer.data.shape[0],
                parent,
                message=(
                    f"No '{video_path.stem}.txt' or '{video_path.stem}.info' file was found. "
                    "Please enter the number of focal planes:"
                ),
            )
            if z is None:
                return

        _reshape_to_hyperstack(viewer, layer, z, parent)

    @open_4d_series_btn.clicked.connect
    def _on_open_4d_series():
        parent = QApplication.activeWindow()
        file_str, _ = QFileDialog.getOpenFileName(
            parent,
            "Locate '4D Format File' or '4D Format File.txt'",
            "",
            "All Files (*)",
        )
        if not file_str:
            return

        format_path = Path(file_str)
        if format_path.name.lower() not in {"4d format file", "4d format file.txt"}:
            reply = QMessageBox.question(
                parent,
                "Unexpected File Name",
                f"Selected '{format_path.name}' instead of '4D Format File' or "
                "'4D Format File.txt'. Continue anyway?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if reply != QMessageBox.Yes:
                return

        try:
            num_planes = _parse_4d_format_file(format_path)
            if num_planes < 1:
                raise ValueError("Focal plane count must be at least 1.")
            movie_paths = [
                _find_focal_plane_movie(format_path.parent, idx)
                for idx in range(1, num_planes + 1)
            ]
        except Exception as exc:
            QMessageBox.warning(parent, "4D Format Error", str(exc))
            return

        try:
            added_layers = viewer.open(
                [str(p) for p in movie_paths],
                stack=True,
            )
            image_layers = [
                l for l in added_layers if isinstance(l, napari.layers.Image)
            ]
            if not image_layers:
                raise RuntimeError("No image data returned by viewer.open(stack=True).")
            layer = image_layers[0]
            layer.name = format_path.parent.name or "4D Hyperstack"
        except Exception as stack_exc:
            try:
                import imageio.v3 as iio

                plane_stacks = [iio.imread(p) for p in movie_paths]
                shapes = {arr.shape for arr in plane_stacks}
                if len(shapes) > 1:
                    QMessageBox.warning(
                        parent,
                        "Dimension Mismatch",
                        f"FocalPlane movies have mismatched dimensions: {sorted(shapes)}.",
                    )
                    return

                hyperstack = np.stack(plane_stacks, axis=0)
                layer = viewer.add_image(
                    hyperstack,
                    name=format_path.parent.name or "4D Hyperstack",
                )
            except Exception as fallback_exc:
                QMessageBox.critical(
                    parent,
                    "Video Load Error",
                    f"Failed to load FocalPlane series as a stack.\n\n"
                    f"napari stack error: {stack_exc}\n"
                    f"imageio fallback error: {fallback_exc}",
                )
                return

        viewer.dims.axis_labels = ("Z", "T", "Y", "X")

    @open_avi_btn.clicked.connect
    def _on_open_pe_avi():
        avi_import_dialog.show(run=True)

    @open_tiff_btn.clicked.connect
    def _on_open_pe_tiff():
        tiff_import_dialog.show(run=True)

    @open_ims_btn.clicked.connect
    def _on_open_ims():
        dialog = QFileDialog()
        dialog.setWindowTitle("Select Imaris (.ims) File")
        dialog.setNameFilter("Imaris Files (*.ims);;All Files (*)")
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)

        if not dialog.exec():
            return

        selected_files = dialog.selectedFiles()
        if not selected_files:
            return

        load_ims_into_viewer(viewer, Path(selected_files[0]))

    return Container(
        widgets=[
            open_movie_btn,
            open_4d_series_btn,
            open_avi_btn,
            open_tiff_btn,
            open_ims_btn,
        ],
        labels=False,
    )


# =====================================================================
# 6. DOCK INTO EXISTING OR NEW NAPARI VIEWER
# =====================================================================
WIDGET_NAME = "4D Tools"
existing_viewer = napari.current_viewer()

if existing_viewer is not None:
    if WIDGET_NAME not in existing_viewer.window.dock_widgets:
        existing_viewer.window.add_dock_widget(
            create_combined_importer_widget(existing_viewer),
            name=WIDGET_NAME,
        )
elif __name__ == "__main__":
    viewer = napari.Viewer()
    viewer.window.add_dock_widget(
        create_combined_importer_widget(viewer),
        name=WIDGET_NAME,
    )
    napari.run()
