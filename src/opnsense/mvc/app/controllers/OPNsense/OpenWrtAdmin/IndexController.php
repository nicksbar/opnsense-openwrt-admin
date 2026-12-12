<?php

/*
 * Copyright (C) 2026 Udo
 *
 * SPDX-License-Identifier: BSD-2-Clause
 */

namespace OPNsense\OpenWrtAdmin;

class IndexController extends \OPNsense\Base\IndexController
{
    public function indexAction()
    {
        $this->view->formDialogRouter = $this->getForm('dialogRouter');
        $this->view->formGridRouter = $this->getFormGrid('dialogRouter');
        $this->view->pick('OPNsense/OpenWrtAdmin/index');
    }
    public function logsAction()
    {
        // Reuse the installed native plugin-log viewer without modifying core.
        $this->view->module = 'core';
        $this->view->scope = 'openwrtadmin';
        $this->view->service = '';
        $this->view->default_log_severity = 'Debug';
        $this->view->pick('OPNsense/OpenWrtAdmin/logs');
    }

}
