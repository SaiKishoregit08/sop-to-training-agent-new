"""Embed reviewed slide narration as native PowerPoint media."""

from collections import defaultdict
from hashlib import sha256
from io import BytesIO

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.media import Video
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.oxml.shapes.picture import CT_Picture
from pptx.util import Pt

from .audio import encode_wav_bytes, silence_pcm
from .service import VoiceGenerationResult


def _slide_audio(result: VoiceGenerationResult) -> dict[int, bytes]:
    """Join a slide's segments with their original pauses in playback order."""
    parts = defaultdict(list)
    ends = {}
    rate = result.timing_manifest.sample_rate_hz
    for segment in result.narration_manifest.segments:
        number = segment.slide_number
        pcm = result.segment_pcm_bytes.get(segment.segment_id)
        if not pcm or segment.sample_rate_hz != rate:
            raise ValueError(f"Slide {number} is missing compatible narration audio.")
        if number in ends:
            parts[number].append(silence_pcm(segment.start_ms - ends[number], rate))
        parts[number].append(pcm)
        ends[number] = segment.end_ms
    return {number: encode_wav_bytes(b"".join(chunks), rate) for number, chunks in parts.items()}


def _add_autoplay(slide, shape_id: int) -> None:
    # Extend the slide's timing root without replacing existing effects or triggers.
    timing = slide._element.get_or_add_timing()
    time_list = timing.get_or_add_tnLst()
    next_id = max((int(value) for value in timing.xpath(".//p:cTn/@id")), default=0) + 1
    roots = timing.xpath('./p:tnLst/p:par/p:cTn[@nodeType="tmRoot"]')
    if roots:
        root = roots[0]
    else:
        parallel = parse_xml(
            f'<p:par {nsdecls("p")}><p:cTn id="{next_id}" dur="indefinite" '
            'restart="never" nodeType="tmRoot"/></p:par>'
        )
        time_list.insert(0, parallel)
        root = parallel[0]
        next_id += 1
    children = root.find(qn("p:childTnLst"))
    if children is None:
        children = parse_xml(f'<p:childTnLst {nsdecls("p")}/>')
        subs = root.find(qn("p:subTnLst"))
        root.insert(root.index(subs) if subs is not None else len(root), children)
    children.append(parse_xml(f"""
        <p:audio {nsdecls('p')}>
          <p:cMediaNode vol="80000" numSld="1" showWhenStopped="1">
            <p:cTn id="{next_id}" fill="hold" display="0">
              <p:stCondLst><p:cond delay="0"/></p:stCondLst>
            </p:cTn>
            <p:tgtEl><p:spTgt spid="{shape_id}"/></p:tgtEl>
          </p:cMediaNode>
        </p:audio>
    """))


def _replay_icon() -> BytesIO:
    """Draw a speaker control for the embedded clip's native media action."""
    icon = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle((1, 1, 62, 62), radius=12, fill="#1e40af", outline="white", width=2)
    draw.polygon(((12, 26), (22, 26), (32, 18), (32, 46), (22, 38), (12, 38)), fill="white")
    draw.arc((22, 19, 47, 45), start=-60, end=60, fill="white", width=3)
    draw.arc((20, 12, 55, 52), start=-58, end=58, fill="white", width=3)
    image = BytesIO()
    icon.save(image, format="PNG")
    return image


def _add_back_controls(deck, narrated_slide_ids: set[int]) -> None:
    """Link Back to a hidden auto-advance slide so PowerPoint enters the target forward."""
    size = min(deck.slide_width, deck.slide_height) // 20
    inset = size // 3
    slide_ids = deck.slides._sldIdLst
    original_entries = {entry.id: entry for entry in slide_ids}
    visible_slides = [slide for slide in deck.slides if slide._element.get("show") not in {"0", "false"}]
    for previous, current in zip(visible_slides, visible_slides[1:]):
        target = previous
        if previous.slide_id in narrated_slide_ids:
            target = deck.slides.add_slide(previous.slide_layout)
            for placeholder in list(target.shapes):
                target.shapes._spTree.remove(placeholder._element)
            target._element.set("show", "0")
            target._element.set("showMasterSp", "0")
            target._element.cSld.set("name", "Narration replay transition")
            target._element.insert_element_before(
                parse_xml(f'<p:transition {nsdecls("p")} advClick="0" advTm="0"/>'),
                "p:timing", "p:extLst",
            )
            slide_ids.insert(slide_ids.index(original_entries[previous.slide_id]), slide_ids[-1])

        button = current.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, deck.slide_width - 3 * size - 2 * inset,
            deck.slide_height - size - inset, 2 * size, size,
        )
        button.name = "Back to previous slide"
        button.fill.solid()
        button.fill.fore_color.rgb = RGBColor.from_string("1E40AF")
        button.line.color.rgb = RGBColor(255, 255, 255)
        frame = button.text_frame
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        paragraph = frame.paragraphs[0]
        paragraph.text = "Back"
        paragraph.alignment = PP_ALIGN.CENTER
        paragraph.font.size = Pt(max(8, size / 25400))
        paragraph.font.bold = True
        paragraph.font.color.rgb = RGBColor(255, 255, 255)
        button.click_action.target_slide = target


def build_narrated_powerpoint(original: bytes, result: VoiceGenerationResult, *, back_controls: bool = False) -> bytes:
    """Return an editable copy with automatic playback and an on-slide replay control."""
    if sha256(original).hexdigest() != result.narration_manifest.source_sha256:
        raise ValueError("Use the original PowerPoint that was used to generate this audio.")
    deck = Presentation(BytesIO(original))
    tracks = _slide_audio(result)
    slide_count = len(deck.slides)
    if not tracks or any(number < 1 or number > slide_count for number in tracks):
        raise ValueError("The generated audio could not be matched to this PowerPoint's slides.")

    poster = _replay_icon()
    size = min(deck.slide_width, deck.slide_height) // 20
    inset = size // 3
    narrated_slide_ids = set()
    for number, wav in tracks.items():
        slide = deck.slides[number - 1]
        narrated_slide_ids.add(slide.slide_id)
        part = slide.part
        _, poster_id = part.get_or_add_image_part(poster)
        media = part.package.get_or_add_media_part(Video.from_blob(wav, "audio/x-wav", "narration.wav"))
        audio_id = part.relate_to(media, RT.AUDIO)
        media_id = part.relate_to(media, RT.MEDIA)
        shape_id = slide.shapes._next_shape_id
        picture = CT_Picture.new_video_pic(
            shape_id, "Narration (Internal Review)", audio_id, media_id, poster_id,
            deck.slide_width - size - inset, deck.slide_height - size - inset, size, size,
        )
        picture.nvPicPr.cNvPr.set("descr", "Play slide narration (internal review)")
        picture.xpath(".//a:videoFile")[0].tag = qn("a:audioFile")
        slide.shapes._spTree.insert_element_before(picture, "p:extLst")
        _add_autoplay(slide, shape_id)

    if back_controls:
        _add_back_controls(deck, narrated_slide_ids)
    output = BytesIO()
    deck.save(output)
    return output.getvalue()
