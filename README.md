# CoreERP

CoreERP is the business-app platform behind the SmartMy products. It is based on Odoo 18 Community. The Python
package is `app`, the server script is `app-bin`, the backend runs at `/app` (old `/odoo` links redirect there), and
no data is sent to Odoo's services (In-App Purchases, SMS, publisher warranty and partner autocomplete are removed).

## Running

Python 3.10 to 3.13 and PostgreSQL are needed.

```sh
pip install -r requirements.txt phonenumbers
./app-bin --addons-path=addons,app/addons -d mydb -i base
```

Then open http://localhost:8069/app.

The ERP's name (error dialogs, messages, the app installed from the browser) is CoreERP unless set with
`erp_name` in the configuration file (or `--erp-name`):

```ini
[options]
erp_name = My ERP
```

## Notes for developers

- Modules import the framework as `app` (`from app import api, fields, models`), not `odoo`.
- Backend links use `/app/...` (for example `/app/action-<xmlid>/<id>`).
- Code from upstream Odoo needs the same changes before it is merged.

## License

CoreERP is a modified version of Odoo Community, released under the GNU LGPL v3. See `LICENSE` and `COPYRIGHT`.
