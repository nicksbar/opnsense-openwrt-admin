<?php
/* SPDX-License-Identifier: BSD-2-Clause */
namespace OPNsense\OpenWrtAdmin;

// OPNsense /ui/openwrtadmin/logs routes to this controller's index action.
class LogsController extends IndexController
{
    public function indexAction()
    {
        return $this->logsAction();
    }
}
