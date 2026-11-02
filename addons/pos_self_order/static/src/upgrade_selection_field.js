import { registry } from "@web/core/registry";
import { selectionField, SelectionField } from "@web/views/fields/selection/selection_field";

/**
 *  The upgrade selection field is intended to be used in config settings for
 *  Enterprise options. Without Enterprise the selection can't be changed.
 */

export class UpgradeSelectionField extends SelectionField {
    setup() {
        super.setup();
        this.isEnterprise = coreerp.info && coreerp.info.isEnterprise;
    }

    async onChange(newValue) {
        if (!this.isEnterprise) {
            newValue.target.value = '"meal"';
        } else {
            super.onChange(...arguments);
        }
    }
}

export const upgradeSelectionField = {
    ...selectionField,
    component: UpgradeSelectionField,
    additionalClasses: [...(selectionField.additionalClasses || []), "o_field_selection"],
};

registry.category("fields").add("upgrade_selection", upgradeSelectionField);
