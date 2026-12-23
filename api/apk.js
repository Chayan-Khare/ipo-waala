// IPO WAALA Android app (APK) direct download.
const APK = require("./apkdata/part0")+require("./apkdata/part1")+require("./apkdata/part2")+require("./apkdata/part3")+require("./apkdata/part4")+require("./apkdata/part5")+require("./apkdata/part6");
module.exports = (req, res) => {
  const buf = Buffer.from(APK, "base64");
  res.setHeader("Content-Type", "application/vnd.android.package-archive");
  res.setHeader("Content-Disposition", 'attachment; filename="IPO-WAALA.apk"');
  res.setHeader("Content-Length", buf.length);
  res.status(200).send(buf);
};
