import { registry } from "@web/core/registry";
import { booleanField, BooleanField } from "@web/views/fields/boolean/boolean_field";

/**
 *  The upgrade boolean field is intended to be used in config settings for
 *  Enterprise features. Without Enterprise its checkbox is disabled.
 */

export class UpgradeBooleanField extends BooleanField {
    static template = "web.UpgradeBooleanField";

    setup() {
        super.setup();
        this.isEnterprise = coreerp.info && coreerp.info.isEnterprise;
    }

    async onChange(newValue) {
        if (!this.isEnterprise) {
            this.props.record.update({ [this.props.name]: false });
        } else {
            super.onChange(...arguments);
        }
    }
}

export const upgradeBooleanField = {
    ...booleanField,
    component: UpgradeBooleanField,
    additionalClasses: [...(booleanField.additionalClasses || []), "o_field_boolean"],
};

registry.category("fields").add("upgrade_boolean", upgradeBooleanField);
