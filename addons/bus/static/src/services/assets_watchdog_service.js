/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";

/**
 * Whether the page runs another edition of the file that was just made. The first page opened after an update makes
 * the new files itself, so it is told of them although it runs them.
 *
 * @param {string} newUrl address of the new file: .../<hash>/<file name>
 * @param {string[]} pageUrls addresses of the scripts and style sheets of the page
 * @returns {boolean} false as well when the page does not use that file at all
 */
export function isPageOutdated(newUrl, pageUrls) {
    const parse = (url) => {
        const [hash, name] = (url || "").split(/[?#]/)[0].split("/").slice(-2);
        // the dark theme has the same script under its own name
        return { hash, name: name && name.replace("web.assets_web_dark.min.js", "web.assets_web.min.js") };
    };
    const made = parse(newUrl);
    const used = pageUrls.map(parse).filter(({ name }) => name && name === made.name);
    return used.length > 0 && !used.some(({ hash }) => hash === made.hash);
}

function getPageUrls() {
    return [...document.querySelectorAll("script[src], link[rel=stylesheet][href]")].map(
        (el) => el.getAttribute("src") || el.getAttribute("href")
    );
}

export const assetsWatchdogService = {
    dependencies: ["bus_service", "notification"],

    start(env, { bus_service, notification }) {
        let isNotificationDisplayed = false;
        let bundleNotifTimerID = null;

        bus_service.subscribe("bundle_changed", ({ url }) => {
            if (isPageOutdated(url, getPageUrls())) {
                displayBundleChangedNotification();
            }
        });
        bus_service.start();

        /**
         * Displays one notification on user's screen when assets have changed
         */
        function displayBundleChangedNotification() {
            if (!isNotificationDisplayed) {
                // Wrap the notification inside a delay.
                // The server may be overwhelmed with recomputing assets
                // We wait until things settle down
                browser.clearTimeout(bundleNotifTimerID);
                bundleNotifTimerID = browser.setTimeout(() => {
                    notification.add(_t("The page appears to be out of date."), {
                        title: _t("Refresh"),
                        type: "warning",
                        sticky: true,
                        buttons: [
                            {
                                name: _t("Refresh"),
                                primary: true,
                                onClick: () => {
                                    browser.location.reload();
                                },
                            },
                        ],
                        onClose: () => {
                            isNotificationDisplayed = false;
                        },
                    });
                    isNotificationDisplayed = true;
                }, getBundleNotificationDelay());
            }
        }

        /**
         * Computes a random delay to avoid hammering the server
         * when bundles change with all the users reloading
         * at the same time
         *
         * @return {number} delay in milliseconds
         */
        function getBundleNotificationDelay() {
            return 10000 + Math.floor(Math.random() * 50) * 1000;
        }
    },
};

registry.category("services").add("assetsWatchdog", assetsWatchdogService);
