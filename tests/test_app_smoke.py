from pathlib import Path

from streamlit.testing.v1 import AppTest

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def test_login_screen_renders_without_authentication_or_api_calls():
    app = AppTest.from_file(str(APP_PATH))
    app.user = {"is_logged_in": False, "email": ""}
    app.run()

    assert not app.exception
    assert app.title[0].value == "企業分析AI"
    assert app.button[0].label == "Googleでログイン"
