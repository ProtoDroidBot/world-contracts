const BaseService = require("../baseService");
const { buildList } = require("../_shared/serviceHelpers");

class DistroMgrService extends BaseService {
  constructor() {
    super("distroMgr");
  }

  Handle_GetDeployedDistributionsForQA() {
    // The local server has no deployed scriptable distributions.
    return buildList();
  }
}

module.exports = DistroMgrService;
