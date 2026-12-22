/* World map (equirectangular, so x/y map linearly to longitude/latitude) for map questions. */
(function () {
  'use strict';
  const { el, t } = window.WQ;
  const meta = document.querySelector('meta[name="wq-map"]');
  const MAP_URL = meta ? meta.content : '';

  const pos = (lat, lon) => ({ left: ((lon + 180) / 360 * 100) + '%', top: ((90 - lat) / 180 * 100) + '%' });

  function dot(cls, lat, lon) {
    const p = pos(lat, lon);
    return el('span', { class: cls, style: `left:${p.left};top:${p.top}` });
  }

  /* Circle of radius km around (lat, lon), drawn as the ellipse it becomes on this projection. */
  function ring(lat, lon, km) {
    const dLat = km / 111.2;
    const dLon = dLat / Math.max(0.05, Math.cos(lat * Math.PI / 180));
    const p = pos(lat, lon);
    return el('span', {
      class: 'map-ring',
      style: `left:${p.left};top:${p.top};width:${2 * dLon / 360 * 100}%;height:${2 * dLat / 180 * 100}%`,
    });
  }

  /*
   * opts: {points: [[lat, lon]], target: {lat, lon, radius_km}, pin: {lat, lon},
   *        onPick(lat, lon) — makes the map clickable, zoom: show zoom buttons}
   * Returns {node, setPin(lat, lon), setPoints(points), setTarget(target)}.
   */
  function create(opts) {
    opts = opts || {};
    const layer = el('div', { class: 'map-layer' });
    const inner = el('div', { class: 'map-inner' + (opts.onPick ? ' pickable' : '') },
      el('img', { src: MAP_URL, alt: t('World map'), draggable: 'false' }), layer);
    const scroll = el('div', { class: 'map-scroll' }, inner);
    let zoom = 1;
    let points = opts.points || [], target = opts.target || null, pin = opts.pin || null;

    function draw() {
      const nodes = points.map(p => dot('map-point', p[0], p[1]));
      if (target && target.lat !== null && target.lat !== undefined && target.lon !== null && target.lon !== undefined) {
        if (target.radius_km) nodes.push(ring(target.lat, target.lon, target.radius_km));
        nodes.push(dot('map-target', target.lat, target.lon));
      }
      if (pin) nodes.push(dot('map-pin', pin.lat, pin.lon));
      layer.replaceChildren(...nodes);
    }

    if (opts.onPick) {
      inner.addEventListener('click', e => {
        const r = inner.getBoundingClientRect();
        const lon = Math.max(-180, Math.min(180, (e.clientX - r.left) / r.width * 360 - 180));
        const lat = Math.max(-90, Math.min(90, 90 - (e.clientY - r.top) / r.height * 180));
        pin = { lat: Math.round(lat * 1e4) / 1e4, lon: Math.round(lon * 1e4) / 1e4 };
        draw();
        opts.onPick(pin.lat, pin.lon);
      });
    }

    function setZoom(z) {
      const old = zoom;
      zoom = Math.max(1, Math.min(8, z));
      // Keep the middle of the visible part in the middle.
      const cx = (scroll.scrollLeft + scroll.clientWidth / 2) / old;
      const cy = (scroll.scrollTop + scroll.clientHeight / 2) / old;
      inner.style.width = (zoom * 100) + '%';
      scroll.scrollLeft = cx * zoom - scroll.clientWidth / 2;
      scroll.scrollTop = cy * zoom - scroll.clientHeight / 2;
    }

    const parts = [scroll];
    if (opts.zoom) {
      parts.push(el('div', { class: 'map-zoom' },
        el('button', { type: 'button', class: 'btn btn-small', 'aria-label': t('Zoom in'), title: t('Zoom in'), onclick: () => setZoom(zoom * 2) }, '+'),
        el('button', { type: 'button', class: 'btn btn-small', 'aria-label': t('Zoom out'), title: t('Zoom out'), onclick: () => setZoom(zoom / 2) }, '−')));
    }
    draw();
    return {
      node: el('div', { class: 'world-map' }, parts),
      setPin(lat, lon) { pin = lat === null || lat === undefined ? null : { lat, lon }; draw(); },
      setPoints(p) { points = p || []; draw(); },
      setTarget(tg) { target = tg; draw(); },
    };
  }

  /* Great-circle distance in km (same as questiontypes.distance_km). */
  function distanceKm(lat1, lon1, lat2, lon2) {
    const r = Math.PI / 180;
    const a = Math.sin((lat2 - lat1) * r / 2) ** 2 +
      Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin((lon2 - lon1) * r / 2) ** 2;
    return 2 * 6371 * Math.asin(Math.min(1, Math.sqrt(a)));
  }

  WQ.map = { create, distanceKm };
})();
