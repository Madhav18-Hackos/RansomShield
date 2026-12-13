import React from "react";
import config from "../../config/copyright.config.json";

export default function CopyrightNotice() {
  return (
    <div className="copyright-notice" role="contentinfo" aria-label="Copyright notice">
      <div className="copyright-attribution">{config.attribution}</div>
      <div className="copyright-text">{config.copyright}</div>
    </div>
  );
}
