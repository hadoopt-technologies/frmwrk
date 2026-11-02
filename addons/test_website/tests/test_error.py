import app.tests
from app.tools import mute_logger


@app.tests.common.tagged('post_install', '-at_install')
class TestWebsiteError(app.tests.HttpCase):

    @mute_logger('app.addons.http_routing.models.ir_http', 'app.http')
    def test_01_run_test(self):
        self.start_tour("/test_error_view", 'test_error_website')
