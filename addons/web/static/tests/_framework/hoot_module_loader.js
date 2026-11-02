// @odoo-module ignore
// ! WARNING: this module must be loaded after `module_loader` but cannot have dependencies !

(function (coreerp) {
    "use strict";

    if (coreerp.define.name.endsWith("(hoot)")) {
        return;
    }

    const name = `${coreerp.define.name} (hoot)`;
    coreerp.define = {
        [name](name, dependencies, factory) {
            return coreerp.loader.define(name, dependencies, factory, !name.endsWith(".hoot"));
        },
    }[name];
})(globalThis.coreerp);
