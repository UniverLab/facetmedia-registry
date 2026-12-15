"""Tests for the ffmpeg package's pure command builders (no binary needed).

``graph`` builds every ffmpeg argument the runner runs, so these tests
pin the exact strings on fixed inputs: the mix filtergraph with ducking,
without ducking and with offsets; the convert arguments with cuts; the
two-pass loudnorm chain; and the loudnorm JSON parser on a block captured
from the bundled 7.0.2-static build (``input_i`` −27.40, offset 1.72).
The licence and the ``convert`` format enum come from the same build, so
the captured ``-version`` and ``-encoders`` lines are pinned too.
"""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "ffmpeg_graph", ROOT / "packages" / "ffmpeg" / "graph.py"
)
assert SPEC is not None and SPEC.loader is not None
graph = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(graph)

#: A loudnorm ``print_format=json`` stderr block captured from the bundled binary.
LOUDNORM_STDERR = """\
[Parsed_loudnorm_0 @ 0x79556c003040]
{
\t"input_i" : "-27.40",
\t"input_tp" : "-7.13",
\t"input_lra" : "3.60",
\t"input_thresh" : "-37.72",
\t"output_i" : "-17.72",
\t"output_tp" : "-1.50",
\t"output_lra" : "1.30",
\t"output_thresh" : "-28.00",
\t"normalization_type" : "dynamic",
\t"target_offset" : "1.72"
}
[out#0/null @ 0x213d7400] video:0KiB audio:3615KiB subtitle:0KiB
size=N/A time=00:00:09.70 bitrate=N/A speed=92.8x
"""

#: The captured measured values the two builders below receive.
MEASURED = {
    "input_i": -27.40,
    "input_tp": -7.13,
    "input_lra": 3.60,
    "input_thresh": -37.72,
    "target_offset": 1.72,
}

#: A ``-version`` first line captured from imageio-ffmpeg 0.6.0's binary.
VERSION_LINE = (
    "ffmpeg version 7.0.2-static https://johnvansickle.com/ffmpeg/  "
    "Copyright (c) 2000-2024 the FFmpeg developers"
)

#: The head and the four codec-enum encoders of a captured ``-encoders`` listing.
ENCODERS_TEXT = """\
Encoders:
 V..... = Video
 A..... = Audio
 S..... = Subtitle
 .F.... = Frame-level multithreading
 ..S... = Slice-level multithreading
 ...X.. = Codec is experimental
 ------
 A....D flac                 FLAC (Free Lossless Audio Codec)
 A....D libmp3lame           libmp3lame MP3 (MPEG audio layer 3) (codec mp3)
 A....D libopus              libopus Opus (codec opus)
 A....D pcm_s16le            PCM signed 16-bit little-endian
"""


def voice(start_s: float = 2.0, gain_db: float = 0.0) -> dict[str, object]:
    return {"role": "voice", "start_s": start_s, "gain_db": gain_db}


def bed(
    start_s: float = 0.0, gain_db: float = -6.0, highpass_hz: object = None
) -> dict[str, object]:
    layer: dict[str, object] = {"role": "bed", "start_s": start_s, "gain_db": gain_db}
    if highpass_hz is not None:
        layer["highpass_hz"] = highpass_hz
    return layer


class TestMixFiltergraph(unittest.TestCase):
    def test_with_ducking_and_offsets(self) -> None:
        got = graph.mix_filtergraph([voice(2.0, 0.0), bed(0.0, -6.0)], True, -12.0)
        self.assertEqual(
            got,
            "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=2000|2000,volume=0dB[l0];"
            "[1:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=0|0,volume=-6dB[l1];"
            "[l0]anull[vsum];[l1]anull[bsum];"
            "[vsum]asplit=2[vout][vkey];[vkey]apad[vkeyp];"
            "[bsum][vkeyp]sidechaincompress=threshold=0.001:ratio=1.375:attack=20:release=300:makeup=1[bduck];"
            "[vout][bduck]amix=inputs=2:normalize=0[mix];"
            "[mix]alimiter=limit=0.891251[out]",
        )

    def test_without_ducking(self) -> None:
        got = graph.mix_filtergraph([voice(), bed()], False, -12.0)
        self.assertEqual(
            got,
            "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=2000|2000,volume=0dB[l0];"
            "[1:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=0|0,volume=-6dB[l1];"
            "[l0]anull[vsum];[l1]anull[bsum];"
            "[vsum][bsum]amix=inputs=2:normalize=0[mix];"
            "[mix]alimiter=limit=0.891251[out]",
        )

    def test_two_voices_sum_and_deeper_duck(self) -> None:
        got = graph.mix_filtergraph([voice(0.0), voice(1.5), bed()], True, -30.0)
        self.assertIn("[l0][l1]amix=inputs=2:normalize=0[vsum]", got)
        self.assertIn("adelay=1500|1500", got)
        self.assertIn("ratio=3.14286", got)

    def test_single_layer_passes_through(self) -> None:
        got = graph.mix_filtergraph([voice(0.0)], True, -12.0)
        self.assertEqual(
            got,
            "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=0|0,volume=0dB[l0];"
            "[l0]anull[vsum];[vsum]alimiter=limit=0.891251[out]",
        )

    def test_bed_only_never_builds_an_empty_voice_sum(self) -> None:
        got = graph.mix_filtergraph([bed(0.0, -6.0)], True, -12.0)
        self.assertEqual(
            got,
            "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=0|0,volume=-6dB[l0];"
            "[l0]anull[mix];[mix]alimiter=limit=0.891251[out]",
        )

    def test_two_beds_sum_without_a_voice(self) -> None:
        got = graph.mix_filtergraph([bed(0.0, 0.0), bed(1.0, -3.0)], True, -12.0)
        self.assertEqual(
            got,
            "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=0|0,volume=0dB[l0];"
            "[1:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=1000|1000,volume=-3dB[l1];"
            "[l0][l1]amix=inputs=2:normalize=0[mix];[mix]alimiter=limit=0.891251[out]",
        )

    def test_bed_highpass_only_on_layers_that_set_it(self) -> None:
        got = graph.mix_filtergraph(
            [voice(2.0, 0.0), bed(0.0, -6.0, highpass_hz=60), bed(1.0, -3.0)],
            True,
            -12.0,
        )
        self.assertIn(
            "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=2000|2000,volume=0dB[l0];",
            got,
        )
        self.assertIn(
            "[1:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            "highpass=f=60,adelay=0|0,volume=-6dB[l1];",
            got,
        )
        self.assertIn(
            "[2:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            "adelay=1000|1000,volume=-3dB[l2];",
            got,
        )
        self.assertEqual(got.count("highpass="), 1)

    def test_bed_highpass_bounds_inclusive(self) -> None:
        for hz in (20, 200):
            with self.subTest(hz=hz):
                got = graph.mix_filtergraph([bed(0.0, -6.0, highpass_hz=hz)], True, -12.0)
                self.assertIn(
                    f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                    f"highpass=f={hz},adelay=0|0,volume=-6dB[l0];",
                    got,
                )

    def test_highpass_refuses_non_bed_and_invalid_values(self) -> None:
        cases: list[tuple[str, list[dict[str, object]], int]] = [
            ("voice layer", [voice(), {**voice(), "highpass_hz": 60}], 1),
            ("missing role", [{"start_s": 0.0, "gain_db": 0.0, "highpass_hz": 60}], 0),
            ("sfx role", [{"role": "sfx", "start_s": 0.0, "gain_db": 0.0, "highpass_hz": 60}], 0),
            ("below min", [bed(highpass_hz=19)], 0),
            ("above max", [bed(highpass_hz=201)], 0),
            ("float", [bed(highpass_hz=60.0)], 0),
            ("bool", [bed(highpass_hz=True)], 0),
            ("string", [bed(highpass_hz="60")], 0),
        ]
        for label, layers, expected_index in cases:
            with self.subTest(label=label):
                with self.assertRaises(ValueError) as ctx:
                    graph.mix_filtergraph(layers, True, -12.0)
                msg = str(ctx.exception)
                self.assertIn(f"layer {expected_index}", msg)
                self.assertIn("20", msg)
                self.assertIn("200", msg)
                self.assertIn("bed", msg)


class TestDuckRatio(unittest.TestCase):
    def test_minus_twelve(self) -> None:
        self.assertEqual(graph.num(graph.duck_ratio(-12.0)), "1.375")

    def test_minus_thirty(self) -> None:
        self.assertEqual(round(graph.duck_ratio(-30.0), 3), 3.143)


class TestNormalizeArgs(unittest.TestCase):
    def test_no_compressor_stage_survives(self) -> None:
        self.assertFalse(hasattr(graph, "COMPRESSOR"))

    def test_two_pass_chain(self) -> None:
        got = graph.normalize_args(Path("in.flac"), Path("out.wav"), -16.0, -1.5, MEASURED, 48000)
        self.assertEqual(
            got,
            [
                "-i",
                "in.flac",
                "-af",
                "loudnorm=I=-16:TP=-1.5:LRA=11:measured_I=-27.4:measured_TP=-7.13"
                ":measured_LRA=3.6:measured_thresh=-37.72:offset=1.72"
                ":linear=true:print_format=summary"
                ",aresample=48000,alimiter=limit=0.841395:attack=5:release=50:level=false",
                "out.wav",
            ],
        )
        self.assertNotIn("acompressor", got[-2])

    def test_measure_chain_is_loudnorm_only(self) -> None:
        self.assertEqual(
            graph.measure_chain(-16.0, -1.5),
            "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json",
        )

    def test_measure_args_decode_to_float_wav(self) -> None:
        self.assertEqual(
            graph.measure_args(Path("in.wav"), Path("m.wav")),
            ["-i", "in.wav", "-acodec", "pcm_f32le", "-f", "wav", "m.wav"],
        )

    def test_channels_asked_reach_the_output(self) -> None:
        got = graph.normalize_args(
            Path("in.flac"), Path("out.wav"), -16.0, -1.5, MEASURED, 48000, channels=2
        )
        self.assertEqual(got[-3:], ["-ac", "2", "out.wav"])

    def test_channels_unasked_stay_out(self) -> None:
        got = graph.normalize_args(Path("in.flac"), Path("out.wav"), -16.0, -1.5, MEASURED, 48000)
        self.assertNotIn("-ac", got)
        self.assertEqual(got[-1], "out.wav")


class TestLimitedNormalizeArgs(unittest.TestCase):
    def test_gain_resample_and_limiter(self) -> None:
        got = graph.limited_normalize_args(Path("in.flac"), Path("out.wav"), 4.5, -1.5, 48000)
        self.assertEqual(
            got,
            [
                "-i",
                "in.flac",
                "-af",
                "volume=4.5dB,aresample=48000,"
                "alimiter=limit=0.841395:attack=5:release=50:level=false",
                "out.wav",
            ],
        )

    def test_channels_asked_reach_the_output(self) -> None:
        got = graph.limited_normalize_args(
            Path("in.flac"), Path("out.wav"), -2.0, -1.0, 44100, channels=1
        )
        self.assertEqual(got[-3:], ["-ac", "1", "out.wav"])
        self.assertIn("alimiter=limit=0.891251:attack=5:release=50:level=false", got[-4])


class TestConvertArgs(unittest.TestCase):
    def test_with_cuts_resample_channels_and_bitrate(self) -> None:
        got = graph.convert_args(
            Path("in.flac"),
            Path("out.ogg"),
            "ogg",
            cut=(0.0, 5.0),
            sample_rate_hz=44100,
            channels=1,
            bitrate_kbps=128,
        )
        self.assertEqual(
            got,
            [
                "-i",
                "in.flac",
                "-ss",
                "0",
                "-to",
                "5",
                "-ar",
                "44100",
                "-ac",
                "1",
                "-c:a",
                "libopus",
                "-b:a",
                "128k",
                "out.ogg",
            ],
        )

    def test_wav_without_options(self) -> None:
        got = graph.convert_args(Path("in.wav"), Path("out.wav"), "wav")
        self.assertEqual(got, ["-i", "in.wav", "-c:a", "pcm_s16le", "out.wav"])

    def test_flac_is_lossless_no_bitrate(self) -> None:
        got = graph.convert_args(Path("in.wav"), Path("out.flac"), "flac")
        self.assertEqual(got, ["-i", "in.wav", "-c:a", "flac", "out.flac"])

    def test_unknown_format_rejected(self) -> None:
        with self.assertRaises(ValueError):
            graph.convert_args(Path("in.wav"), Path("out.aac"), "aac")


class TestCleanPreChain(unittest.TestCase):
    def test_left_picks_the_left_channel(self) -> None:
        self.assertEqual(
            graph.clean_pre_chain("left"),
            "pan=mono|c0=c0,highpass=f=80,afftdn=nf=-25",
        )

    def test_right_picks_the_right_channel(self) -> None:
        self.assertEqual(
            graph.clean_pre_chain("right"),
            "pan=mono|c0=c1,highpass=f=80,afftdn=nf=-25",
        )

    def test_mix_downmixes_with_aformat_not_a_pan_sum(self) -> None:
        """aformat leaves 1-channel mono at unity gain; a 0.5+0.5 pan would halve it."""
        got = graph.clean_pre_chain("mix")
        self.assertEqual(got, "aformat=channel_layouts=mono,highpass=f=80,afftdn=nf=-25")
        self.assertNotIn("pan=", got)

    def test_highpass_zero_disables_it(self) -> None:
        self.assertEqual(
            graph.clean_pre_chain("left", highpass_hz=0),
            "pan=mono|c0=c0,afftdn=nf=-25",
        )

    def test_highpass_cutoff_is_the_one_asked(self) -> None:
        self.assertEqual(
            graph.clean_pre_chain("right", highpass_hz=120),
            "pan=mono|c0=c1,highpass=f=120,afftdn=nf=-25",
        )

    def test_denoise_off_leaves_the_chain_alone(self) -> None:
        self.assertEqual(
            graph.clean_pre_chain("mix", denoise=False),
            "aformat=channel_layouts=mono,highpass=f=80",
        )

    def test_unknown_channel_rejected(self) -> None:
        with self.assertRaises(ValueError):
            graph.clean_pre_chain("center")


class TestCleanPreArgs(unittest.TestCase):
    def test_channel_chain_to_a_float_wav(self) -> None:
        got = graph.clean_pre_args(Path("in.flac"), Path("pre.wav"), "right")
        self.assertEqual(
            got,
            [
                "-i",
                "in.flac",
                "-vn",
                "-af",
                "pan=mono|c0=c1,highpass=f=80,afftdn=nf=-25",
                "-acodec",
                "pcm_f32le",
                "-f",
                "wav",
                "pre.wav",
            ],
        )

    def test_options_reach_the_chain(self) -> None:
        got = graph.clean_pre_args(
            Path("in.flac"), Path("pre.wav"), "mix", denoise=False, highpass_hz=0
        )
        self.assertEqual(
            got,
            [
                "-i",
                "in.flac",
                "-vn",
                "-af",
                "aformat=channel_layouts=mono",
                "-acodec",
                "pcm_f32le",
                "-f",
                "wav",
                "pre.wav",
            ],
        )


class TestMixArgs(unittest.TestCase):
    def test_inputs_then_graph_then_map(self) -> None:
        got = graph.mix_args("GRAPH", [Path("a.flac"), Path("b.flac")], Path("out.wav"))
        self.assertEqual(
            got,
            [
                "-i",
                "a.flac",
                "-i",
                "b.flac",
                "-filter_complex",
                "GRAPH",
                "-map",
                "[out]",
                "out.wav",
            ],
        )


class TestLoudnormJson(unittest.TestCase):
    def test_captured_block_floats_only(self) -> None:
        got = graph.loudnorm_json(LOUDNORM_STDERR)
        self.assertEqual(
            got,
            {
                "input_i": -27.40,
                "input_tp": -7.13,
                "input_lra": 3.60,
                "input_thresh": -37.72,
                "output_i": -17.72,
                "output_tp": -1.50,
                "output_lra": 1.30,
                "output_thresh": -28.00,
                "target_offset": 1.72,
            },
        )

    def test_last_block_wins(self) -> None:
        first = '{\n"input_i" : "-9.99",\n"target_offset" : "0.00"\n}\n'
        self.assertEqual(graph.loudnorm_json(first + LOUDNORM_STDERR)["input_i"], -27.40)

    def test_no_block_raises(self) -> None:
        with self.assertRaises(ValueError):
            graph.loudnorm_json("no braces here")


class TestBuild(unittest.TestCase):
    def test_version_line_and_id(self) -> None:
        self.assertEqual(graph.version_line(VERSION_LINE + "\nlibavutil ..."), VERSION_LINE)
        self.assertEqual(graph.version_id(VERSION_LINE), "7.0.2-static")

    def test_encoder_names_skip_headers(self) -> None:
        names = graph.encoder_names(ENCODERS_TEXT)
        self.assertEqual(names, {"flac", "libmp3lame", "libopus", "pcm_s16le"})
        self.assertNotIn("=", names)

    def test_format_enum_matches_the_build(self) -> None:
        names = graph.encoder_names(ENCODERS_TEXT)
        self.assertEqual(set(graph.CODECS.values()), names)
        self.assertEqual(graph.LOSSY, {"mp3", "ogg"})


class FxFiltergraphTest(unittest.TestCase):
    """The reverb graph: convolution with the dry path on, wet as a volume step, the tail kept."""

    def test_whole_clip_convolves_the_clip_and_keeps_the_tail(self) -> None:
        text = graph.fx_filtergraph(0.3, 0.25, sample_rate_hz=16000)
        self.assertIn("apad=pad_dur=0.35", text)
        self.assertIn(
            "[w][1:a]afir=dry=1:wet=1:gtype=none:irnorm=-1:irfmt=mono,volume=0.3[wet]", text
        )
        self.assertIn("amix=inputs=2:normalize=0:duration=first[out]", text)

    def test_window_places_the_reverb_at_start_with_fades(self) -> None:
        text = graph.fx_filtergraph(0.3, 0.25, window=(0.5, 1.0), sample_rate_hz=16000)
        self.assertIn("atrim=start=0.5:end=1", text)
        self.assertIn("afade=t=in:st=0:d=0.03", text)
        self.assertIn("afade=t=out:st=0.47:d=0.03", text)
        self.assertIn("adelay=8000S:all=1", text)

    def test_finalize_lowers_by_the_given_gain_in_16_bit(self) -> None:
        args = graph.fx_finalize_args(Path("raw.wav"), Path("out.wav"), -2.5)
        self.assertEqual(args[args.index("-af") + 1], "volume=-2.5dB")
        self.assertEqual(args[args.index("-c:a") + 1], "pcm_s16le")


if __name__ == "__main__":
    unittest.main()
