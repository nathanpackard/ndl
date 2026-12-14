// A sample volume made in the browser, in the viewer's NDLV format (version 1, 8-bit): a soft-edged
// ball with a smaller bright ball off-centre, so the three slice directions look different.
(function () {
	'use strict';

	var size = [96, 80, 64];
	var header = 7 + 4 * size.length;
	var buffer = new ArrayBuffer(header + size[0] * size[1] * size[2]);
	var view = new DataView(buffer);
	'NDLV'.split('').forEach(function (c, i) { view.setUint8(i, c.charCodeAt(0)); });
	view.setUint8(4, 1); // version
	view.setUint8(5, 0); // unsigned 8-bit
	view.setUint8(6, size.length);
	size.forEach(function (n, i) { view.setUint32(7 + 4 * i, n, true); });

	function ball(x, y, z, cx, cy, cz, radius) {
		var d = Math.sqrt((x - cx) * (x - cx) + (y - cy) * (y - cy) + (z - cz) * (z - cz));
		return Math.max(0, Math.min(1, (radius - d) / 3));
	}

	var data = new Uint8Array(buffer, header);
	var i = 0;
	for (var z = 0; z < size[2]; z++) {
		for (var y = 0; y < size[1]; y++) {
			for (var x = 0; x < size[0]; x++) {
				data[i++] = Math.round(110 * ball(x, y, z, 48, 40, 32, 30) + 145 * ball(x, y, z, 60, 32, 36, 10));
			}
		}
	}

	NDLViewer.create(document.getElementById('viewer'), buffer);
})();
