import pytest

from badstate.protocol import JobSpec, Step
from badstate.queue import MAX_ATTEMPTS, Queue


def job(salt=""):
    return JobSpec(engine="t", inputs=[], steps=[Step(argv=["true"])], salt=salt)


def anything(_spec):
    return True


@pytest.fixture
def queue(tmp_path):
    return Queue(tmp_path / "queue.db")


def result(spec, attempt_id):
    return {"job_id": spec.job_id, "attempt_id": attempt_id}


def test_a_job_id_depends_on_the_question_only():
    assert job().job_id == job().job_id
    assert job("1").job_id != job("2").job_id


def test_confirmations_come_from_different_hosts(queue):
    queue.enqueue("r", job(), "", confirm=2)
    assert len(queue.lease("r", "a", 4, anything)) == 1
    assert queue.lease("r", "a", 4, anything) == []
    assert len(queue.lease("r", "b", 4, anything)) == 1
    assert queue.lease("r", "c", 4, anything) == []


def test_a_host_with_a_result_in_the_ledger_is_skipped(queue):
    queue.enqueue("r", job(), "", confirm=1, skip=["a"])
    assert queue.lease("r", "a", 4, anything) == []
    assert len(queue.lease("r", "b", 4, anything)) == 1


def test_a_result_is_recorded_once_and_for_its_own_job(queue):
    spec = job()
    queue.enqueue("r", spec, "")
    [(attempt_id, _)] = queue.lease("r", "a", 1, anything)
    assert not queue.record(attempt_id, result(job("other"), attempt_id))
    assert queue.record(attempt_id, result(spec, attempt_id))
    assert not queue.record(attempt_id, result(spec, attempt_id))
    assert [row["type"] for row in queue.events("r")].count("Record") == 1


def test_files_stay_until_the_result_is_recorded(queue):
    spec = job()
    queue.enqueue("r", spec, "")
    [(attempt_id, _)] = queue.lease("r", "a", 1, anything)
    with pytest.raises(ValueError):
        queue.ack(attempt_id)
    queue.record(attempt_id, result(spec, attempt_id))
    queue.ack(attempt_id)
    queue.ack(attempt_id)
    assert [row["type"] for row in queue.events("r")].count("Ack") == 1


def test_a_recorded_attempt_stays_visible_until_its_ack(queue):
    """BP-002: a controller that restarts must find files of recorded attempts."""
    spec = job()
    queue.enqueue("r", spec, "")
    [(attempt_id, _)] = queue.lease("r", "a", 1, anything)
    queue.record(attempt_id, result(spec, attempt_id))
    assert [row["attempt_id"] for row in queue.unacked("a")] == [attempt_id]
    queue.ack(attempt_id)
    assert queue.unacked("a") == []


def test_a_late_result_of_a_lost_attempt_counts(queue):
    spec = job()
    queue.enqueue("r", spec, "")
    [(attempt_id, _)] = queue.lease("r", "a", 1, anything)
    queue.lose(attempt_id, "no answer")
    assert queue.record(attempt_id, result(spec, attempt_id))
    assert queue.progress("r")["done"] == 1


def test_two_results_from_one_host_are_one_confirmation(queue):
    """BP-004: a host that looked lost can return after it ran the job again."""
    spec = job()
    queue.enqueue("r", spec, "", confirm=2)
    [(first, _)] = queue.lease("r", "a", 1, anything)
    queue.lose(first, "no answer")
    [(second, _)] = queue.lease("r", "a", 1, anything)
    queue.record(second, result(spec, second))
    queue.record(first, result(spec, first))
    assert queue.progress("r")["done"] == 0


def test_a_job_that_always_fails_ends(queue):
    queue.enqueue("r", job(), "")
    for _ in range(MAX_ATTEMPTS):
        [(attempt_id, _)] = queue.lease("r", "a", 1, anything)
        queue.fail(attempt_id, "broken")
    assert queue.lease("r", "a", 1, anything) == []
    assert queue.progress("r")["exhausted"] == 1


def test_a_lost_attempt_whose_runner_died_is_final(queue):
    spec = job()
    queue.enqueue("r", spec, "")
    [(attempt_id, _)] = queue.lease("r", "a", 1, anything)
    queue.lose(attempt_id, "no answer")
    with pytest.raises(ValueError):
        queue.ack(attempt_id)
    assert queue.fail(attempt_id, "the runner died")
    assert not queue.record(attempt_id, result(spec, attempt_id))
    queue.ack(attempt_id)
