<?php
/* SPDX-License-Identifier: BSD-2-Clause */
namespace OPNsense\OpenWrtAdmin;

class ConfigurationController extends \OPNsense\Base\IndexController
{
    public function indexAction()
    {
        $this->view->pick('OPNsense/OpenWrtAdmin/configuration');
    }
}
