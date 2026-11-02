# Part of Odoo. See LICENSE file for full copyright and licensing details.
{
    'name': "Spreadsheet dashboard for eLearning",
    'version': '1.0',
    'category': 'Hidden',
    'summary': 'Spreadsheet',
    'description': 'Spreadsheet',
    'depends': ['spreadsheet_dashboard', 'website_sale_slides'],
    'data': [
        "data/dashboards.xml",
    ],
    'installable': True,
    'auto_install': False,  # CoreERP: SmartMy dashboards run on ht_dashboard, Odoo's spreadsheets are not installed
    'license': 'LGPL-3',
}
