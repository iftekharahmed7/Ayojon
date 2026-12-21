// Module 2, feature 1 - the maps, and Module 4 - Google Maps.
//   #vendor-map       search page and vendor page: shows the pins from #map-pins
//   #location-picker  vendor's edit-profile page: click to choose the business location
//
// With GOOGLE_MAPS_API_KEY in .env the page has #google-maps-settings and the maps use Google Maps.
// Without a key, or when Google refuses the key or cannot be reached, the free OpenStreetMap map
// (Leaflet) is used instead, so the page always has a map.

(function () {
  var BANGLADESH = [23.8, 90.4];

  // ----- shared pieces --------------------------------------------------------------
  function line(parent, text, className) {
    var div = document.createElement("div");
    div.textContent = text;             // textContent, so a vendor's name can never run as code
    if (className) { div.className = className; }
    parent.appendChild(div);
  }

  function popup(pin) {
    var box = document.createElement("div");
    line(box, pin.name, "fw-bold");
    line(box, pin.category + ", " + pin.city);
    line(box, pin.price);
    if (pin.free !== null) { line(box, pin.free ? "Free on your date" : "Booked on your date"); }
    [["See vendor", pin.url, false],
     ["Open in Google Maps", "https://www.google.com/maps/search/?api=1&query=" + pin.lat + "," + pin.lng, true]
    ].forEach(function (item) {
      var link = document.createElement("a");
      link.textContent = item[0];
      link.href = item[1];
      if (item[2]) { link.target = "_blank"; link.rel = "noopener"; }
      link.className = "d-block";
      box.appendChild(link);
    });
    return box;
  }

  function focusCity(box, pins) {
    var city = box.getAttribute("data-focus-city");
    return pins.filter(function (pin) { return !city || pin.city === city; });
  }

  function onShowPin(box, show) {
    // "Show on map" buttons next to the search results
    document.addEventListener("click", function (event) {
      var button = event.target.closest("[data-show-pin]");
      if (!button) { return; }
      box.scrollIntoView({ block: "nearest" });
      show(button.getAttribute("data-show-pin"));
    });
  }

  function pickerFields() {
    var lat = document.getElementById("latitude");
    var lng = document.getElementById("longitude");
    var text = document.getElementById("location-text");
    return {
      lat: lat, lng: lng,
      start: (lat.value && lng.value && !isNaN(lat.value) && !isNaN(lng.value))
        ? { lat: Number(lat.value), lng: Number(lng.value) } : null,
      write: function (point) {
        lat.value = point ? point.lat.toFixed(6) : "";
        lng.value = point ? point.lng.toFixed(6) : "";
        text.textContent = point ? "Pin: " + lat.value + ", " + lng.value : "No pin yet";
      }
    };
  }

  // ----- Leaflet (OpenStreetMap, free, no key) ---------------------------------------------
  var leaflet = {
    makeMap: function (box) {
      var map = L.map(box, { scrollWheelZoom: false }).setView(BANGLADESH, 7);
      var picture = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        // OpenStreetMap only answers when it is told which site is asking.
        referrerPolicy: "strict-origin-when-cross-origin",
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
      }).addTo(map);
      var note = document.querySelector(".map-note");
      if (note) {
        picture.on("tileerror", function () { note.hidden = false; });
        picture.on("tileload", function () { note.hidden = true; });
      }
      return map;
    },

    showVendors: function (box, pins) {
      var map = leaflet.makeMap(box);
      var markers = {};
      // Vendors that are close together share one box ("5 vendors") until the map is zoomed in.
      var group = L.markerClusterGroup({
        showCoverageOnHover: false, maxClusterRadius: 26,
        iconCreateFunction: function (cluster) {
          return L.divIcon({ className: "map-cluster", html: cluster.getChildCount() + " vendors", iconSize: [86, 28] });
        }
      });
      pins.forEach(function (pin) {
        var icon = L.divIcon({
          className: "map-pin" + (pin.free === false ? " map-pin-booked" : ""),
          html: String(pin.number), iconSize: [28, 28]
        });
        markers[pin.id] = L.marker([pin.lat, pin.lng], { icon: icon, title: pin.name, alt: pin.name, riseOnHover: true })
          .bindPopup(popup(pin));
        group.addLayer(markers[pin.id]);
      });
      map.addLayer(group);

      var first = focusCity(box, pins);
      if (first.length === 1) {
        map.setView([first[0].lat, first[0].lng], 14);
      } else if (first.length > 1) {
        map.fitBounds(first.map(function (pin) { return [pin.lat, pin.lng]; }), { padding: [30, 30], maxZoom: 15 });
      }
      onShowPin(box, function (id) {
        var marker = markers[id];
        if (!marker) { return; }
        map.setView(marker.getLatLng(), 15, { animate: false });
        group.zoomToShowLayer(marker, function () { marker.openPopup(); });
      });
    },

    pickLocation: function (box) {
      var fields = pickerFields();
      var map = leaflet.makeMap(box);
      var marker = null;
      function place(point) {
        if (!marker) {
          marker = L.marker(point, { draggable: true, title: "Your business" }).addTo(map);
          marker.on("dragend", function () { fields.write(marker.getLatLng()); });
        }
        marker.setLatLng(point);
        fields.write(marker.getLatLng());
      }
      if (fields.start) {
        place([fields.start.lat, fields.start.lng]);
        map.setView(marker.getLatLng(), 14);
      } else {
        fields.write(null);
        map.setView(BANGLADESH, 10);
      }
      map.on("click", function (event) { place(event.latlng); });
      document.getElementById("location-clear").addEventListener("click", function () {
        if (marker) { marker.remove(); marker = null; }
        fields.write(null);
      });
    }
  };

  // ----- Google Maps (Module 4) --------------------------------------------------------------
  var google_ = {
    makeMap: function (box, settings, center, zoom) {
      return new google.maps.Map(box, {
        center: { lat: center[0], lng: center[1] }, zoom: zoom, mapId: settings.mapId,
        gestureHandling: "cooperative", streetViewControl: false, mapTypeControl: false, fullscreenControl: true
      });
    },

    pinElement: function (pin) {
      var el = document.createElement("div");
      el.className = "map-pin" + (pin.free === false ? " map-pin-booked" : "");
      el.style.width = "28px";
      el.style.height = "28px";
      el.textContent = String(pin.number);
      return el;
    },

    showVendors: function (box, pins, settings) {
      var map = google_.makeMap(box, settings, BANGLADESH, 7);
      var info = new google.maps.InfoWindow();
      var markers = {};
      pins.forEach(function (pin) {
        var marker = new google.maps.marker.AdvancedMarkerElement({
          map: map, position: { lat: pin.lat, lng: pin.lng }, title: pin.name, content: google_.pinElement(pin)
        });
        marker.addListener("click", function () { info.setContent(popup(pin)); info.open({ map: map, anchor: marker }); });
        markers[pin.id] = { marker: marker, pin: pin };
      });

      var first = focusCity(box, pins);
      if (first.length === 1) {
        map.setCenter({ lat: first[0].lat, lng: first[0].lng });
        map.setZoom(14);
      } else if (first.length > 1) {
        var bounds = new google.maps.LatLngBounds();
        first.forEach(function (pin) { bounds.extend({ lat: pin.lat, lng: pin.lng }); });
        map.fitBounds(bounds, 30);
      }
      onShowPin(box, function (id) {
        var item = markers[id];
        if (!item) { return; }
        map.setCenter({ lat: item.pin.lat, lng: item.pin.lng });
        map.setZoom(15);
        info.setContent(popup(item.pin));
        info.open({ map: map, anchor: item.marker });
      });
    },

    pickLocation: function (box, settings) {
      var fields = pickerFields();
      var start = fields.start ? [fields.start.lat, fields.start.lng] : BANGLADESH;
      var map = google_.makeMap(box, settings, start, fields.start ? 14 : 10);
      var marker = null;
      function place(latLng) {
        if (!marker) {
          marker = new google.maps.marker.AdvancedMarkerElement({ map: map, position: latLng, title: "Your business", gmpDraggable: true });
          marker.addListener("dragend", function () { fields.write(toPlain(marker.position)); });
        }
        marker.position = latLng;
        if (!marker.map) { marker.map = map; }
        fields.write(toPlain(latLng));
      }
      function toPlain(position) {
        return { lat: typeof position.lat === "function" ? position.lat() : position.lat,
                 lng: typeof position.lng === "function" ? position.lng() : position.lng };
      }
      if (fields.start) { place(fields.start); } else { fields.write(null); }
      map.addListener("click", function (event) { place(event.latLng); });
      document.getElementById("location-clear").addEventListener("click", function () {
        if (marker) { marker.map = null; marker = null; }
        fields.write(null);
      });
    },

    load: function (settings, ready, failed) {
      var done = false;
      window.__ayojonGoogleReady = function () { if (!done) { done = true; ready(); } };
      // Google calls this when the key is wrong or not allowed for this site.
      window.gm_authFailure = function () { failed("Google refused the Maps key"); };
      var script = document.createElement("script");
      script.src = "https://maps.googleapis.com/maps/api/js?key=" + encodeURIComponent(settings.key) +
        "&loading=async&libraries=marker&v=weekly&callback=__ayojonGoogleReady";
      script.async = true;
      script.onerror = function () { if (!done) { done = true; failed("Google Maps could not be reached"); } };
      document.head.appendChild(script);
      setTimeout(function () { if (!done) { done = true; failed("Google Maps took too long"); } }, 10000);
    }
  };

  // ----- start ----------------------------------------------------------------------------------
  var vendorMap = document.getElementById("vendor-map");
  var pinData = document.getElementById("map-pins");
  var picker = document.getElementById("location-picker");
  var settingsTag = document.getElementById("google-maps-settings");
  if (!(vendorMap && pinData) && !picker) { return; }
  var pins = vendorMap && pinData ? JSON.parse(pinData.textContent) : null;

  function fresh(box) {
    // A clean copy of the map box, so the backup map does not draw on top of a broken one.
    var copy = box.cloneNode(false);
    box.parentNode.replaceChild(copy, box);
    return copy;
  }

  var usingLeaflet = false;
  function useLeaflet() {
    if (usingLeaflet || !window.L) { return; }      // already switched, or the map library did not load
    usingLeaflet = true;
    if (vendorMap) { vendorMap = fresh(vendorMap); leaflet.showVendors(vendorMap, pins); }
    if (picker) { picker = fresh(picker); leaflet.pickLocation(picker); }
  }

  if (!settingsTag) { useLeaflet(); return; }
  var settings = JSON.parse(settingsTag.textContent);
  google_.load(settings, function () {
    try {
      if (vendorMap) { google_.showVendors(vendorMap, pins, settings); }
      if (picker) { google_.pickLocation(picker, settings); }
    } catch (error) {
      useLeaflet();
    }
  }, function (reason) {
    if (window.console) { console.warn(reason + ". Using the OpenStreetMap map instead."); }
    useLeaflet();
  });
})();
