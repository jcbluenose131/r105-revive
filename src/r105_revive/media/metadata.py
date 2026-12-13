"""MP4 Spatial Media V2 and JPEG GPano XMP metadata injection.

This module rewrites the MP4 moov atom in place. The interesting part is the
chunk offset bookkeeping: injecting the st3d and sv3d boxes grows the moov
atom, and when the moov atom physically precedes the mdat atom every stco and
co64 chunk offset of every track (video *and* audio) has to be shifted by the
same delta, otherwise the file decodes into garbage.
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

CONTAINER_BOXES = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"udta"}
SAMPLE_ENTRY_TYPES = {b"avc1", b"avc3", b"hvc1", b"hev1", b"mp4v", b"vp09", b"av01"}
XMP_NAMESPACE = b"http://ns.adobe.com/xap/1.0/\x00"


@dataclass(frozen=True)
class MetadataCheckResult:
    ok: bool
    path: Path
    details: str


def _make_box(box_type, payload):
    assert len(box_type) == 4
    total = 8 + len(payload)
    if total <= 0xFFFFFFFF:
        return struct.pack(">I4s", total, box_type) + payload
    return struct.pack(">I4sQ", 1, box_type, total + 8) + payload


def build_spatial_v2_boxes(source_tag="r105-revive"):
    """Return the (st3d, sv3d) box payloads for Spatial Media V2."""
    # st3d: FullBox(version=0, flags=0) + stereo_mode=0 (monoscopic)
    st3d = _make_box(b"st3d", struct.pack(">IB", 0, 0))
    # svhd: FullBox(0,0) + null-terminated UTF-8 metadata_source
    svhd = _make_box(b"svhd", struct.pack(">I", 0) + source_tag.encode("utf-8") + b"\x00")
    # prhd: FullBox(0,0) + yaw(0), pitch(0), roll(0) as int32 fixed 16.16
    prhd = _make_box(b"prhd", struct.pack(">Iiii", 0, 0, 0, 0))
    # equi: FullBox(0,0) + bounds top/bottom/left/right (all 0 = full sphere)
    equi = _make_box(b"equi", struct.pack(">IIIII", 0, 0, 0, 0, 0))
    proj = _make_box(b"proj", prhd + equi)
    sv3d = _make_box(b"sv3d", svhd + proj)
    return st3d, sv3d


def _iter_boxes(buf, start=0, end=None):
    limit = len(buf) if end is None else end
    pos = start
    while pos + 8 <= limit:
        size32, btype = struct.unpack_from(">I4s", buf, pos)
        hdr_size = 8
        if size32 == 1:
            if pos + 16 > limit:
                break
            box_size = struct.unpack_from(">Q", buf, pos + 8)[0]
            hdr_size = 16
        elif size32 == 0:
            box_size = limit - pos
        else:
            box_size = size32
        if box_size < hdr_size or pos + box_size > limit:
            break
        yield pos, hdr_size, box_size, btype
        pos += box_size


def _inject_into_stsd(stsd_payload, st3d_box, sv3d_box):
    # stsd FullBox header: 4B version/flags + 4B entry_count
    if len(stsd_payload) < 8:
        return stsd_payload
    ver_flags_count = stsd_payload[:8]
    entry_count = struct.unpack_from(">I", stsd_payload, 4)[0]
    if entry_count < 1:
        return stsd_payload

    out_entries = bytearray()
    pos = 8
    injected = False
    for _idx in range(entry_count):
        if pos + 8 > len(stsd_payload):
            out_entries.extend(stsd_payload[pos:])
            break
        esize, etype = struct.unpack_from(">I4s", stsd_payload, pos)
        if esize < 8 or pos + esize > len(stsd_payload):
            out_entries.extend(stsd_payload[pos:])
            break
        entry_bytes = stsd_payload[pos : pos + esize]
        if not injected and etype in SAMPLE_ENTRY_TYPES and len(entry_bytes) >= 86:
            fixed_header = entry_bytes[8:86]
            children = bytearray()
            for cpos, _chdr, csize, ctype in _iter_boxes(entry_bytes, 86, len(entry_bytes)):
                if ctype in (b"st3d", b"sv3d"):
                    continue
                children.extend(entry_bytes[cpos : cpos + csize])
            children.extend(st3d_box)
            children.extend(sv3d_box)
            out_entries.extend(_make_box(etype, fixed_header + bytes(children)))
            injected = True
        else:
            out_entries.extend(entry_bytes)
        pos += esize

    return ver_flags_count + bytes(out_entries)


def _is_video_trak(trak_payload):
    for pos, hdr, size, btype in _iter_boxes(trak_payload):
        if btype == b"mdia":
            mdia_payload = trak_payload[pos + hdr : pos + size]
            for mpos, mhdr, msize, mbtype in _iter_boxes(mdia_payload):
                if mbtype == b"hdlr":
                    hdlr_payload = mdia_payload[mpos + mhdr : mpos + msize]
                    return len(hdlr_payload) >= 12 and hdlr_payload[8:12] == b"vide"
    return False


def _rebuild_moov_with_spatial(moov_payload, st3d_box, sv3d_box, delta=0):
    def walk_container(buf, btype_parent):
        out = bytearray()
        for pos, hdr, size, btype in _iter_boxes(buf):
            payload = buf[pos + hdr : pos + size]
            if btype == b"trak" and _is_video_trak(payload):
                out.extend(_make_box(b"trak", walk_container(payload, b"trak")))
            elif btype in {b"mdia", b"minf", b"stbl"}:
                out.extend(_make_box(btype, walk_container(payload, btype)))
            elif btype == b"stsd" and btype_parent == b"stbl":
                out.extend(_make_box(b"stsd", _inject_into_stsd(payload, st3d_box, sv3d_box)))
            elif delta != 0 and btype == b"stco" and len(payload) >= 8:
                count = struct.unpack_from(">I", payload, 4)[0]
                new_p = bytearray(payload[:8])
                for i in range(count):
                    off = struct.unpack_from(">I", payload, 8 + i * 4)[0]
                    new_p.extend(struct.pack(">I", off + delta))
                out.extend(_make_box(b"stco", bytes(new_p)))
            elif delta != 0 and btype == b"co64" and len(payload) >= 8:
                count = struct.unpack_from(">I", payload, 4)[0]
                new_p = bytearray(payload[:8])
                for i in range(count):
                    off = struct.unpack_from(">Q", payload, 8 + i * 8)[0]
                    new_p.extend(struct.pack(">Q", off + delta))
                out.extend(_make_box(b"co64", bytes(new_p)))
            else:
                out.extend(buf[pos : pos + size])
        return bytes(out)

    def shift_all_tracks(buf, shift):
        if shift == 0:
            return buf
        out = bytearray()
        for pos, hdr, size, btype in _iter_boxes(buf):
            payload = buf[pos + hdr : pos + size]
            if btype in CONTAINER_BOXES:
                out.extend(_make_box(btype, shift_all_tracks(payload, shift)))
            elif btype == b"stco" and len(payload) >= 8:
                count = struct.unpack_from(">I", payload, 4)[0]
                new_p = bytearray(payload[:8])
                for i in range(count):
                    off = struct.unpack_from(">I", payload, 8 + i * 4)[0]
                    new_p.extend(struct.pack(">I", off + shift))
                out.extend(_make_box(b"stco", bytes(new_p)))
            elif btype == b"co64" and len(payload) >= 8:
                count = struct.unpack_from(">I", payload, 4)[0]
                new_p = bytearray(payload[:8])
                for i in range(count):
                    off = struct.unpack_from(">Q", payload, 8 + i * 8)[0]
                    new_p.extend(struct.pack(">Q", off + shift))
                out.extend(_make_box(b"co64", bytes(new_p)))
            else:
                out.extend(buf[pos : pos + size])
        return bytes(out)

    injected_payload = walk_container(moov_payload, b"moov")
    new_moov_tmp = _make_box(b"moov", injected_payload)
    if delta == 0:
        return new_moov_tmp
    return _make_box(b"moov", shift_all_tracks(injected_payload, delta))


def inject_video_360_metadata(input_mp4, output_mp4, source_tag="r105-revive"):
    """Inject Spatial Media V2 metadata into an MP4 and write it to output_mp4."""
    data = Path(input_mp4).read_bytes()
    st3d_box, sv3d_box = build_spatial_v2_boxes(source_tag)
    top_boxes = list(_iter_boxes(data))
    moov_idx = next((i for i, b in enumerate(top_boxes) if b[3] == b"moov"), None)
    mdat_idx = next((i for i, b in enumerate(top_boxes) if b[3] == b"mdat"), None)
    if moov_idx is None:
        return MetadataCheckResult(False, Path(output_mp4), "Missing moov atom")

    m_pos, m_hdr, m_size, _ = top_boxes[moov_idx]
    moov_payload = data[m_pos + m_hdr : m_pos + m_size]
    pass1_moov = _rebuild_moov_with_spatial(moov_payload, st3d_box, sv3d_box, delta=0)
    delta = len(pass1_moov) - m_size

    # Only shift chunk offsets if moov sits BEFORE mdat (for example with +faststart)
    shift = delta if (mdat_idx is not None and moov_idx < mdat_idx) else 0
    final_moov = _rebuild_moov_with_spatial(moov_payload, st3d_box, sv3d_box, delta=shift)

    new_data = data[:m_pos] + final_moov + data[m_pos + m_size :]
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_mp4.with_suffix(".tmp.mp4")
    tmp_path.write_bytes(new_data)
    shutil.move(str(tmp_path), str(output_mp4))
    return MetadataCheckResult(
        True, output_mp4, "Injected sv3d/st3d (delta=%d, shift=%d)" % (delta, shift)
    )


def verify_video_360_metadata(mp4_path, ffprobe_bin="ffprobe"):
    """Return True when ffprobe reports an equirectangular Spherical Mapping stream."""
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_streams",
        "-of",
        "json",
        str(mp4_path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except Exception:
        return False
    if res.returncode != 0:
        return False
    try:
        info = json.loads(res.stdout or "{}")
    except json.JSONDecodeError:
        return False
    for stream in info.get("streams", []):
        if stream.get("codec_type") != "video":
            continue
        for sd in stream.get("side_data_list", []) or []:
            if (
                sd.get("side_data_type") == "Spherical Mapping"
                and sd.get("projection") == "equirectangular"
            ):
                return True
    return False


def _read_jpeg_dimensions(jpeg_bytes):
    pos = 2
    n = len(jpeg_bytes)
    while pos + 4 < n:
        if jpeg_bytes[pos] != 0xFF:
            break
        marker = jpeg_bytes[pos + 1]
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            pos += 2
            continue
        if marker == 0xDA:
            break
        seg_len = struct.unpack_from(">H", jpeg_bytes, pos + 2)[0]
        if marker in (
            0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF
        ):
            h, w = struct.unpack_from(">HH", jpeg_bytes, pos + 5)
            return w, h
        pos += 2 + seg_len
    raise ValueError("Could not determine JPEG dimensions from SOF marker")


def inject_photo_gpano_metadata(input_jpg, output_jpg, width=None, height=None):
    """Write a GPano XMP APP1 segment so the still opens as a panorama."""
    raw = Path(input_jpg).read_bytes()
    if not raw.startswith(b"\xFF\xD8"):
        return MetadataCheckResult(False, Path(output_jpg), "Not a valid JPEG")
    if width and height:
        w, h = width, height
    else:
        w, h = _read_jpeg_dimensions(raw)

    xmp_xml = (
        '<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:GPano="http://ns.adobe.com/photoshop/1.0/panorama/">'
        "<GPano:UsePanoramaViewer>True</GPano:UsePanoramaViewer>"
        "<GPano:ProjectionType>equirectangular</GPano:ProjectionType>"
        f"<GPano:FullPanoWidthPixels>{int(w)}</GPano:FullPanoWidthPixels>"
        f"<GPano:FullPanoHeightPixels>{int(h)}</GPano:FullPanoHeightPixels>"
        f"<GPano:CroppedAreaImageWidthPixels>{int(w)}</GPano:CroppedAreaImageWidthPixels>"
        f"<GPano:CroppedAreaImageHeightPixels>{int(h)}</GPano:CroppedAreaImageHeightPixels>"
        "<GPano:CroppedAreaLeftPixels>0</GPano:CroppedAreaLeftPixels>"
        "<GPano:CroppedAreaTopPixels>0</GPano:CroppedAreaTopPixels>"
        f"<GPano:StitchingSoftware>{escape('R105-Revive Studio')}</GPano:StitchingSoftware>"
        "</rdf:Description></rdf:RDF></x:xmpmeta>"
        '<?xpacket end="w"?>'
    ).encode("utf-8")

    app1_payload = XMP_NAMESPACE + xmp_xml
    app1_segment = b"\xFF\xE1" + struct.pack(">H", len(app1_payload) + 2) + app1_payload

    out = bytearray(b"\xFF\xD8")
    out.extend(app1_segment)
    pos = 2
    while pos + 2 <= len(raw):
        if raw[pos] != 0xFF:
            out.extend(raw[pos:])
            break
        marker = raw[pos + 1]
        if marker == 0xDA:
            out.extend(raw[pos:])
            break
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            out.extend(raw[pos : pos + 2])
            pos += 2
            continue
        seg_len = struct.unpack_from(">H", raw, pos + 2)[0]
        seg_end = pos + 2 + seg_len
        if marker == 0xE1 and raw[pos + 4 : pos + 4 + len(XMP_NAMESPACE)] == XMP_NAMESPACE:
            pos = seg_end
            continue  # strip the old XMP APP1, preserve any EXIF APP1
        out.extend(raw[pos:seg_end])
        pos = seg_end

    output_jpg = Path(output_jpg)
    output_jpg.parent.mkdir(parents=True, exist_ok=True)
    output_jpg.write_bytes(bytes(out))
    return MetadataCheckResult(True, output_jpg, "Injected GPano XMP (%dx%d)" % (w, h))


def jpeg_has_gpano(jpeg_path):
    """Return True when the JPEG carries a GPano XMP APP1 segment."""
    try:
        raw = Path(jpeg_path).read_bytes()
    except OSError:
        return False
    return b"GPano:ProjectionType" in raw and b"http://ns.adobe.com/xap/1.0/" in raw
