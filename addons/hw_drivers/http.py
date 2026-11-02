# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

import app


def db_list(force=False, host=None):
    return []

app.http.db_list = db_list
