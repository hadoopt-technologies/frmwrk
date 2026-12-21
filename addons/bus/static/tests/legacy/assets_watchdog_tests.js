/** @odoo-module alias=@bus/../tests/assets_watchdog_tests default=false */

import { getPyEnv, startServer } from "@bus/../tests/helpers/mock_python_environment";
import { addBusServicesToRegistry } from "@bus/../tests/helpers/test_utils";
import { assetsWatchdogService, isPageOutdated } from "@bus/services/assets_watchdog_service";

import { registerCleanup } from "@web/../tests/helpers/cleanup";
import { patchWithCleanup } from "@web/../tests/helpers/utils";
import { click, contains } from "@web/../tests/utils";
import { createWebClient } from "@web/../tests/webclient/helpers";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";

QUnit.module("Bus Assets WatchDog");

QUnit.test("can listen on bus and displays notifications in DOM", async (assert) => {
    await startServer();
    addBusServicesToRegistry();
    registry.category("services").add("assetsWatchdog", assetsWatchdogService);
    patchWithCleanup(browser, {
        setTimeout(fn) {
            return super.setTimeout(fn, 0);
        },
    });
    patchWithCleanup(browser.location, {
        reload: () => assert.step("reloadPage"),
    });
    const script = document.createElement("script");
    script.type = "text/plain"; // not to be fetched
    script.setAttribute("src", "/web/assets/0000001/web.assets_web.min.js");
    document.head.append(script);
    registerCleanup(() => script.remove());
    await createWebClient({});
    const pyEnv = await getPyEnv();
    pyEnv["bus.bus"]._sendone("broadcast", "bundle_changed", {
        url: "/web/assets/0000002/web.assets_web.min.js",
    });
    await contains(".o_notification", { text: "The page appears to be out of date." });
    await click(".o_notification_buttons .btn-primary", { text: "Refresh" });
    assert.verifySteps(["reloadPage"]);
});

QUnit.test("only a page with another edition of the file is out of date", (assert) => {
    const js = "/web/assets/aaaaaaa/web.assets_web.min.js";
    const css = "/web/assets/bbbbbbb/web.assets_web.min.css";
    assert.notOk(isPageOutdated(js, [js, css]), "it made the file itself");
    assert.ok(isPageOutdated("/web/assets/ccccccc/web.assets_web.min.js", [js, css]));
    assert.ok(isPageOutdated("/web/assets/ccccccc/web.assets_web.min.css", [js, css]));
    const dark = "/web/assets/aaaaaaa/web.assets_web_dark.min.js";
    assert.notOk(isPageOutdated(js, [dark]), "the dark theme has the same script");
    assert.ok(isPageOutdated("/web/assets/ccccccc/web.assets_web.min.js", [dark]));
    assert.notOk(isPageOutdated("/web/assets/debug/web.assets_web.js", [js, css]), "made for debug mode");
    assert.notOk(isPageOutdated(js, ["/web/assets/ddddddd/web.assets_frontend.min.js"]), "a portal page");
    assert.notOk(isPageOutdated(undefined, [js]));
});
