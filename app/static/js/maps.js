// Module 2, feature 1 - the maps. Uses Leaflet (free, no key needed) with OpenStreetMap.
//   #vendor-map       search page and vendor page: shows the pins from #map-pins
//   #location-picker  vendor's edit-profile page: click to choose the business location

(function () {
  var BANGLADESH = [23.8, 90.4];

  function makeMap(box) {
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
  }

  // ----- search page and vendor page ------------------------------------------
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

  function showVendors(box, pins) {
    var map = makeMap(box);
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

    var city = box.getAttribute("data-focus-city");
    var first = pins.filter(function (pin) { return !city || pin.city === city; });
    if (first.length === 1) {
      map.setView([first[0].lat, first[0].lng], 14);
    } else if (first.length > 1) {
      map.fitBounds(first.map(function (pin) { return [pin.lat, pin.lng]; }), { padding: [30, 30], maxZoom: 15 });
    }

    document.addEventListener("click", function (event) {
      var button = event.target.closest("[data-show-pin]");
      var marker = button && markers[button.getAttribute("data-show-pin")];
      if (!marker) { return; }
      box.scrollIntoView({ block: "nearest" });
      map.setView(marker.getLatLng(), 15, { animate: false });
      group.zoomToShowLayer(marker, function () { marker.openPopup(); });
    });
  }

  // ----- vendor's edit-profile page ---------------------------------------------
  function pickLocation(box) {
    var lat = document.getElementById("latitude");
    var lng = document.getElementById("longitude");
    var text = document.getElementById("location-text");
    var map = makeMap(box);
    var marker = null;

    function write(point) {
      lat.value = point ? point.lat.toFixed(6) : "";
      lng.value = point ? point.lng.toFixed(6) : "";
      text.textContent = point ? "Pin: " + lat.value + ", " + lng.value : "No pin yet";
    }
    function place(point) {
      if (!marker) {
        marker = L.marker(point, { draggable: true, title: "Your business" }).addTo(map);
        marker.on("dragend", function () { write(marker.getLatLng()); });
      }
      marker.setLatLng(point);
      write(marker.getLatLng());
    }

    if (lat.value && lng.value && !isNaN(lat.value) && !isNaN(lng.value)) {
      place([Number(lat.value), Number(lng.value)]);
      map.setView(marker.getLatLng(), 14);
    } else {
      write(null);
      map.setView(BANGLADESH, 10);
    }
    map.on("click", function (event) { place(event.latlng); });
    document.getElementById("location-clear").addEventListener("click", function () {
      if (marker) { marker.remove(); marker = null; }
      write(null);
    });
  }

  if (!window.L) { return; }      // the map library did not load
  var vendorMap = document.getElementById("vendor-map");
  var pinData = document.getElementById("map-pins");
  if (vendorMap && pinData) { showVendors(vendorMap, JSON.parse(pinData.textContent)); }
  var picker = document.getElementById("location-picker");
  if (picker) { pickLocation(picker); }
})();
