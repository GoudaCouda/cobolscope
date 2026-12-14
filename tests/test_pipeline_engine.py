"""
Unit tests for cobolscope.pipeline.AnalysisPipeline.
"""

from pathlib import Path
import tempfile
import pytest

from cobolscope.pipeline import AnalysisPipeline, PipelineConfig, ProgressEventType, ProgressEvent


def test_pipeline_jcl_single_file():
    jcl_path = Path("tests/fixtures/jcl/BILLCL01_3step.jcl")
    assert jcl_path.exists()

    events = []
    def on_progress(evt: ProgressEvent):
        events.append(evt)

    result = AnalysisPipeline.run(
        target=jcl_path,
        on_progress=on_progress,
    )

    assert result.is_batch is False
    assert result.success is True
    assert result.exit_code == 0
    assert len(result.jobs) == 1
    assert "BILLCL01" in result.jobs

    job_res = result.jobs["BILLCL01"]
    assert job_res.status == "SUCCESS"
    assert job_res.model is not None
    assert len(job_res.model.steps) == 3

    # Verify structured progress events were emitted
    event_types = [e.event_type for e in events]
    assert ProgressEventType.TARGET_DISCOVERED in event_types
    assert ProgressEventType.JOB_PARSED in event_types


def test_pipeline_jcl_single_file_with_output():
    jcl_path = Path("tests/fixtures/jcl/BILLCL01_3step.jcl")
    assert jcl_path.exists()

    with tempfile.TemporaryDirectory() as tmp_dir:
        out_path = Path(tmp_dir) / "output"
        result = AnalysisPipeline.run(
            target=jcl_path,
            output_dir=out_path,
        )

        assert result.success is True
        assert out_path.exists()

        job_res = result.jobs["BILLCL01"]
        assert "ir" in job_res.artifacts
        assert "graph" in job_res.artifacts
        assert "html" in job_res.artifacts

        assert (out_path / job_res.artifacts["ir"]).exists()
        assert (out_path / job_res.artifacts["graph"]).exists()
        assert (out_path / job_res.artifacts["html"]).exists()


def test_pipeline_cobol_single_file_with_artifacts():
    cbl_path = Path("tests/fixtures/TEST-DATA-DICT.cbl")
    assert cbl_path.exists()

    with tempfile.TemporaryDirectory() as tmp_dir:
        out_path = Path(tmp_dir) / "output"
        config = PipelineConfig(
            generate_dictionary=True,
            generate_graph=True,
            dict_format="markdown",
            graph_format="html",
        )
        result = AnalysisPipeline.run(
            target=cbl_path,
            config=config,
            output_dir=out_path,
        )

        assert result.is_batch is False
        assert result.success is True
        assert len(result.programs) == 1

        prog_res = list(result.programs.values())[0]
        assert prog_res.status == "SUCCESS"
        assert prog_res.model is not None
        assert "data_dictionary" in prog_res.artifacts
        assert "unit_data" in prog_res.artifacts

        assert (out_path / prog_res.artifacts["data_dictionary"]).exists()
        assert (out_path / prog_res.artifacts["unit_data"]).exists()
        assert result.portal_index_path is not None
        assert result.portal_index_path.exists()


def test_single_file_graph_and_dict_to_html_file_builds_portal_without_overwrite():
    cbl_path = Path("tests/fixtures/TEST-DATA-DICT.cbl")
    assert cbl_path.exists()

    with tempfile.TemporaryDirectory() as tmp_dir:
        out_html = Path(tmp_dir) / "TSTDIC01.html"
        config = PipelineConfig(
            generate_dictionary=True,
            generate_graph=True,
            dict_format="html",
            graph_format="html",
        )
        result = AnalysisPipeline.run(
            target=cbl_path,
            config=config,
            output_dir=out_html,
        )

        assert result.success is True
        assert result.portal_index_path == out_html.resolve()
        assert out_html.exists()
        portal_text = out_html.read_text(encoding="utf-8")
        assert 'id="tab-dict"' in portal_text
        assert 'id="native-graph-view"' in portal_text
        assert 'id="content-frame"' not in portal_text

        prog_res = list(result.programs.values())[0]
        assert prog_res.artifacts["unit_data"] == "data/TSTDIC01.js"
        assert not (Path(tmp_dir) / "TSTDIC01_graph.html").exists()
        assert not (Path(tmp_dir) / "TSTDIC01_dict.html").exists()
        unit_text = (Path(tmp_dir) / "data" / "TSTDIC01.js").read_text(encoding="utf-8")
        assert "data_dictionary" in unit_text
        assert "call_graph" in unit_text


def test_single_file_output_dir_defaults_to_full_portal():
    cbl_path = Path("tests/fixtures/TEST-DATA-DICT.cbl")
    assert cbl_path.exists()

    with tempfile.TemporaryDirectory() as tmp_dir:
        site_dir = Path(tmp_dir) / "site"
        result = AnalysisPipeline.run(
            target=cbl_path,
            config=PipelineConfig(dict_format="html"),
            output_dir=site_dir,
        )

        assert result.success is True
        assert result.portal_index_path == (site_dir / "index.html").resolve()
        assert result.portal_index_path.exists()
        assert (site_dir / "data" / "TSTDIC01.js").exists()
        assert not (site_dir / "TSTDIC01.html").exists()
        assert not (site_dir / "TSTDIC01_dict.html").exists()
        assert (site_dir / "portfolio_graph.js").exists()


def test_single_file_single_artifact_writes_directly_to_out_file():
    cbl_path = Path("tests/fixtures/TEST-DATA-DICT.cbl")
    assert cbl_path.exists()

    with tempfile.TemporaryDirectory() as tmp_dir:
        out_csv = Path(tmp_dir) / "only_dict.csv"
        result = AnalysisPipeline.run(
            target=cbl_path,
            config=PipelineConfig(
                generate_dictionary=True,
                dict_format="csv",
            ),
            output_dir=out_csv,
        )

        assert result.success is True
        assert result.portal_index_path is None
        assert out_csv.exists()
        assert not (Path(tmp_dir) / "index.html").exists()
        assert "Field Name" in out_csv.read_text(encoding="utf-8")


def test_pipeline_batch_directory():
    jcl_dir = Path("tests/fixtures/jcl")
    assert jcl_dir.exists()

    with tempfile.TemporaryDirectory() as tmp_dir:
        out_path = Path(tmp_dir) / "batch_out"
        result = AnalysisPipeline.run(
            target=jcl_dir,
            output_dir=out_path,
        )

        assert result.is_batch is True
        assert result.success is True
        assert len(result.jobs) >= 4
        assert result.manifest is not None
        assert result.portal_index_path is not None
        assert result.portal_index_path.exists()
        assert (out_path / "manifest.json").exists()


def test_pipeline_nonexistent_target():
    with pytest.raises(FileNotFoundError):
        AnalysisPipeline.run("nonexistent_path_xyz_123")
