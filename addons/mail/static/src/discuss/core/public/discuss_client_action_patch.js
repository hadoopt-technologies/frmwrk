import { DiscussClientAction } from "@mail/core/public_web/discuss_client_action";
import { WelcomePage } from "@mail/discuss/core/public/welcome_page";
import { useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { hideRecordId, showRecordIds } from "@web/core/browser/record_token";
import { patch } from "@web/core/utils/patch";

DiscussClientAction.components = { ...DiscussClientAction.components, WelcomePage };
patch(DiscussClientAction.prototype, {
    setup() {
        super.setup(...arguments);
        this.publicState = useState({
            welcome: this.store.shouldDisplayWelcomeView,
        });
        if (this.store.isChannelTokenSecret) {
            // Change the URL to avoid leaking the invitation link.
            browser.history.replaceState(
                browser.history.state,
                null,
                `/discuss/channel/${hideRecordId(this.store.discuss_public_thread.id)}${browser.location.search}`
            );
        }
        browser.addEventListener("popstate", () => this.restoreDiscussThread(this.props));
    },
    getActiveId() {
        const currentURL = new URL(browser.location);
        const part = showRecordIds(currentURL.pathname).match(/\/discuss\/channel\/([^/]+)$/)?.[1];
        // a guest has no key for the code in the address: it is the channel of this page
        const id = /^\d+$/.test(part) ? part : part && this.store.discuss_public_thread?.id;
        return id ? `discuss.channel_${id}` : null;
    },
    async restoreDiscussThread() {
        await super.restoreDiscussThread(...arguments);
        this.publicState.welcome ||=
            this.store.shouldDisplayWelcomeView ??
            this.store.discuss.thread?.defaultDisplayMode === "video_full_screen";
        this.store.shouldDisplayWelcomeView = this.publicState.welcome;
    },
    closeWelcomePage() {
        this.publicState.welcome = false;
        this.store.shouldDisplayWelcomeView = false;
    },
});
