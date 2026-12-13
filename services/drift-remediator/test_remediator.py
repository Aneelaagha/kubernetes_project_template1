import remediator


def test_environment_from_namespace():
    app = {"metadata": {"labels": {}, "name": "api"}, "spec": {"destination": {"namespace": "team-dev"}}}
    assert remediator.environment_of(app) == "dev"


def test_environment_from_label_wins():
    app = {"metadata": {"labels": {"environment": "prod"}, "name": "api"}, "spec": {"destination": {}}}
    assert remediator.environment_of(app) == "prod"
