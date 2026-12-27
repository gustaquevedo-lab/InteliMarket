// components/visita/RouteMapView.tsx
import React, { useRef, useState, useMemo, useEffect } from 'react';
import {
  View,
  Text,
  StyleSheet,
  TouchableOpacity,
  Linking,
  ActivityIndicator,
} from 'react-native';
import { WebView } from 'react-native-webview';
import { Ionicons } from '@expo/vector-icons';
import { useTheme } from '@/hooks/useTheme';
import { RouteStop, visitaTerminada } from './VisitCard';
import { calculateDistanceMeters, formatDistance } from '@/lib/location';
import { haptic } from '@/lib/haptics';

/** Un cliente sin GPS cargado no se dibuja: ponerlo en un lugar supuesto manda al vendedor a otra parte. */
const tieneGps = (s: RouteStop) => !!Number(s.latitud) && !!Number(s.longitud);

interface RouteMapViewProps {
  stops: RouteStop[];
  userLocation?: { latitude: number; longitude: number } | null;
  onSelectStop: (stop: RouteStop) => void;
  onStartVisit: (stop: RouteStop) => void;
  onOpenLocationModal?: (stop: RouteStop) => void;
}

export function RouteMapView({
  stops,
  userLocation,
  onSelectStop,
  onStartVisit,
  onOpenLocationModal,
}: RouteMapViewProps) {
  const { theme, isDark } = useTheme();
  const webViewRef = useRef<WebView | null>(null);
  const [estadoMapa, setEstadoMapa] = useState<'cargando' | 'listo' | 'error'>('cargando');
  const [intento, setIntento] = useState(0);

  const enMapa = useMemo(() => stops.filter(tieneGps), [stops]);
  const sinGps = stops.length - enMapa.length;

  const [activeId, setActiveId] = useState<string | null>(null);
  const activeStop = stops.find((s) => s.customer_id === activeId) ?? enMapa[0] ?? stops[0] ?? null;

  const handleMarkerSelect = (customerId: string) => {
    haptic.light();
    const found = enMapa.find((s) => s.customer_id === customerId);
    if (found) {
      setActiveId(customerId);
      webViewRef.current?.injectJavaScript(
        `if (window.panToMarker) { window.panToMarker('${customerId}', ${Number(found.latitud)}, ${Number(found.longitud)}); } true;`
      );
    }
  };

  const centerOnUser = () => {
    haptic.medium();
    if (webViewRef.current && userLocation) {
      webViewRef.current.injectJavaScript(
        `if (window.centerOnCoords) { window.centerOnCoords(${userLocation.latitude}, ${userLocation.longitude}); } true;`
      );
    }
  };

  const fitAllStops = () => {
    haptic.light();
    if (webViewRef.current) {
      webViewRef.current.injectJavaScript(
        `if (window.fitRouteBounds) { window.fitRouteBounds(); } true;`
      );
    }
  };

  const activeDistance =
    userLocation && activeStop && tieneGps(activeStop)
      ? formatDistance(
          calculateDistanceMeters(
            userLocation.latitude,
            userLocation.longitude,
            Number(activeStop.latitud),
            Number(activeStop.longitud)
          )
        )
      : null;

  const serializedStops = useMemo(() => {
    return enMapa.map((stop, index) => {
      const isCompleted = visitaTerminada(stop.estado);
      const isInProgress = stop.estado === 'abierta';
      const isMoroso = (stop.documentos_vencidos ?? 0) > 0;

      let pinBg = '#0284C7'; // Cyan por defecto
      if (isCompleted) pinBg = '#10B981';
      else if (isInProgress) pinBg = '#2563EB';
      else if (isMoroso) pinBg = '#DC2626';

      const orderNum = stop.orden_visita > 0 ? stop.orden_visita : index + 1;

      return {
        customer_id: stop.customer_id,
        lat: Number(stop.latitud),
        lng: Number(stop.longitud),
        pinBg,
        orderNum,
      };
    });
  }, [enMapa]);

  // La posición del vendedor se mueve dentro del mapa ya cargado; rehacerlo en cada paso lo recarga entero.
  const posicion = userLocation ? `${userLocation.latitude}, ${userLocation.longitude}` : null;
  useEffect(() => {
    if (estadoMapa === 'listo' && posicion) {
      webViewRef.current?.injectJavaScript(`window.moverVendedor && window.moverVendedor(${posicion}); true;`);
    }
  }, [estadoMapa, posicion]);

  const googleMapsHtml = useMemo(() => {
    return `<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <style>
    * { -webkit-tap-highlight-color: transparent; }
    html, body, #map {
      height: 100%;
      width: 100%;
      margin: 0;
      padding: 0;
      background: ${isDark ? '#0f172a' : '#f8fafc'};
    }
    .custom-pin {
      position: absolute;
      transform: translate(-50%, -50%);
      width: 28px;
      height: 28px;
      border-radius: 50%;
      color: #ffffff;
      font-weight: 800;
      font-size: 12px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      display: flex;
      align-items: center;
      justify-content: center;
      box-shadow: 0 3px 8px rgba(0,0,0,0.35);
      cursor: pointer;
      user-select: none;
      transition: transform 0.15s ease;
    }
    .custom-pin.active {
      transform: translate(-50%, -50%) scale(1.3);
      border-color: #ffffff !important;
      box-shadow: 0 5px 14px rgba(0,0,0,0.55);
      z-index: 9999 !important;
    }
    .user-pulse-dot {
      position: absolute;
      transform: translate(-50%, -50%);
      width: 18px;
      height: 18px;
      background: #0284C7;
      border-radius: 50%;
      border: 3px solid #ffffff;
      box-shadow: 0 0 0 4px rgba(2, 132, 199, 0.45);
      animation: pulse 2s infinite;
    }
    @keyframes pulse {
      0% { box-shadow: 0 0 0 2px rgba(2, 132, 199, 0.6); }
      70% { box-shadow: 0 0 0 10px rgba(2, 132, 199, 0); }
      100% { box-shadow: 0 0 0 2px rgba(2, 132, 199, 0); }
    }
  </style>
</head>
<body>
  <div id="map"></div>
  <script>
    var map;
    var markers = {};
    var stops = ${JSON.stringify(serializedStops)};
    var activeId = stops.length ? stops[0].customer_id : '';
    function avisar(type, detalle) {
      if (window.ReactNativeWebView) window.ReactNativeWebView.postMessage(JSON.stringify({ type: type, detalle: detalle }));
    }
    window.onerror = function(m) { avisar('MAP_ERROR', String(m)); };
    window.gm_authFailure = function() { avisar('MAP_ERROR', 'clave de Google Maps rechazada'); };
    var isDark = ${isDark ? 'true' : 'false'};

    function initGoogleMap() {
      var mapOptions = {
        center: stops.length ? { lat: stops[0].lat, lng: stops[0].lng } : { lat: -22.548, lng: -55.728 },
        zoom: 14,
        disableDefaultUI: true,
        zoomControl: false,
        mapTypeControl: false,
        streetViewControl: false,
        fullscreenControl: false,
        styles: isDark ? [
          { elementType: 'geometry', stylers: [{ color: '#1e293b' }] },
          { elementType: 'labels.text.stroke', stylers: [{ color: '#0f172a' }] },
          { elementType: 'labels.text.fill', stylers: [{ color: '#94a3b8' }] },
          { featureType: 'road', elementType: 'geometry', stylers: [{ color: '#334155' }] },
          { featureType: 'road', elementType: 'labels.text.fill', stylers: [{ color: '#cbd5e1' }] },
          { featureType: 'water', elementType: 'geometry', stylers: [{ color: '#0f172a' }] },
          { featureType: 'poi', stylers: [{ visibility: 'simplified' }] }
        ] : []
      };

      map = new google.maps.Map(document.getElementById('map'), mapOptions);

      // Custom Overlay View for HTML markers
      function HTMLMarker(lat, lng, html) {
        this.lat = lat;
        this.lng = lng;
        this.pos = new google.maps.LatLng(lat, lng);
        this.div = html;
        this.setMap(map);
      }
      HTMLMarker.prototype = new google.maps.OverlayView();
      HTMLMarker.prototype.onAdd = function() {
        var panes = this.getPanes();
        panes.overlayMouseTarget.appendChild(this.div);
      };
      HTMLMarker.prototype.draw = function() {
        var overlayProjection = this.getProjection();
        if (!overlayProjection) return;
        var p = overlayProjection.fromLatLngToDivPixel(this.pos);
        if (p) {
          this.div.style.left = p.x + 'px';
          this.div.style.top = p.y + 'px';
        }
      };
      HTMLMarker.prototype.onRemove = function() {
        if (this.div && this.div.parentNode) {
          this.div.parentNode.removeChild(this.div);
        }
      };

      // Marcador del vendedor
      var vendedor = null;
      window.moverVendedor = function(lat, lng) {
        if (vendedor) vendedor.setMap(null);
        var uEl = document.createElement('div');
        uEl.className = 'user-pulse-dot';
        vendedor = new HTMLMarker(lat, lng, uEl);
      };

      // Marcadores numerados de paradas
      var bounds = new google.maps.LatLngBounds();

      stops.forEach(function(s) {
        var isAct = s.customer_id === activeId;
        var border = isAct ? '3px solid #FFFFFF' : '2px solid rgba(0,0,0,0.25)';

        var el = document.createElement('div');
        el.className = 'custom-pin' + (isAct ? ' active' : '');
        el.style.backgroundColor = s.pinBg;
        el.style.border = border;
        el.textContent = s.orderNum;

        el.addEventListener('click', function(e) {
          e.stopPropagation();
          if (window.ReactNativeWebView) {
            window.ReactNativeWebView.postMessage(JSON.stringify({ type: 'SELECT_STOP', id: s.customer_id }));
          }
        });

        markers[s.customer_id] = { marker: new HTMLMarker(s.lat, s.lng, el), el: el };
        bounds.extend({ lat: s.lat, lng: s.lng });
      });

      // Ajuste de encuadre
      if (stops.length > 1) {
        map.fitBounds(bounds, { top: 60, right: 60, bottom: 150, left: 60 });
      }

      window.fitRouteBounds = function() {
        if (stops.length > 0) {
          map.fitBounds(bounds, { top: 60, right: 60, bottom: 150, left: 60 });
        }
      };

      window.panToMarker = function(id, lat, lng) {
        Object.keys(markers).forEach(function(k) { markers[k].el.classList.toggle('active', k === id); });
        map.panTo({ lat: lat, lng: lng });
        map.setZoom(16);
      };

      window.centerOnCoords = function(lat, lng) {
        map.panTo({ lat: lat, lng: lng });
        map.setZoom(16);
      };

      avisar('MAP_READY');
    }
  </script>
  <script src="https://maps.googleapis.com/maps/api/js?key=AIzaSyAcrqfAFWcq7jNQr8glEnKPsMYwxq5DvLk&callback=initGoogleMap&loading=async" async defer onerror="avisar('MAP_ERROR', 'sin conexión')"></script>
</body>
</html>`;
  }, [isDark, serializedStops]);

  // Con otro contenido el mapa vuelve a empezar; el aviso de listo llega desde adentro.
  useEffect(() => setEstadoMapa('cargando'), [googleMapsHtml]);

  return (
    <View style={styles.container}>
      <WebView
        key={intento}
        ref={webViewRef}
        originWhitelist={['*']}
        source={{ html: googleMapsHtml }}
        style={styles.map}
        javaScriptEnabled={true}
        domStorageEnabled={true}
        onMessage={(event) => {
          try {
            const data = JSON.parse(event.nativeEvent.data);
            if (data.type === 'MAP_READY') setEstadoMapa((e) => (e === 'error' ? e : 'listo'));
            if (data.type === 'MAP_ERROR') {
              console.warn('Mapa:', data.detalle);
              setEstadoMapa('error');
            }
            if (data.type === 'SELECT_STOP' && data.id) {
              handleMarkerSelect(data.id);
            }
          } catch {}
        }}
      />

      {/* Indicador de carga no bloqueante */}
      {estadoMapa === 'cargando' && (
        <View
          style={[
            styles.loadingBadge,
            { backgroundColor: isDark ? 'rgba(30, 41, 59, 0.92)' : 'rgba(255, 255, 255, 0.92)' },
          ]}
        >
          <ActivityIndicator size="small" color={theme.primary} />
          <Text style={[styles.loadingBadgeText, { color: theme.textSecondary }]}>
            Iniciando mapa...
          </Text>
        </View>
      )}

      {estadoMapa === 'error' && (
        <View style={[styles.emptyOverlay, { backgroundColor: theme.card }]}>
          <Ionicons name="cloud-offline-outline" size={40} color={theme.textMuted} />
          <Text style={[styles.emptyText, { color: theme.textSecondary }]}>
            El mapa no se pudo cargar: necesita internet. La ruta está completa en «Lista».
          </Text>
          <TouchableOpacity
            onPress={() => {
              setEstadoMapa('cargando');
              setIntento((i) => i + 1);
            }}
          >
            <Text style={[styles.emptyText, { color: theme.primary, fontWeight: '700' }]}>Reintentar</Text>
          </TouchableOpacity>
        </View>
      )}

      {sinGps > 0 && estadoMapa === 'listo' && (
        <View style={[styles.unmappedBanner, { backgroundColor: isDark ? '#332400' : '#FEF3C7' }]}>
          <Ionicons name="information-circle" size={16} color="#D97706" />
          <Text style={[styles.unmappedText, { color: isDark ? '#FDE68A' : '#92400E' }]}>
            {`${sinGps} ${sinGps === 1 ? 'cliente' : 'clientes'} sin ubicación: solo en «Lista»`}
          </Text>
        </View>
      )}

      {/* Botones flotantes de mapa: Ajustar Ruta y Mi Posición */}
      <View style={styles.fabControls}>
        <TouchableOpacity
          style={[styles.mapFabBtn, { backgroundColor: isDark ? '#1E293B' : '#FFFFFF' }]}
          onPress={fitAllStops}
          activeOpacity={0.8}
          accessibilityLabel="Ajustar mapa a la ruta"
        >
          <Ionicons name="scan-outline" size={20} color={theme.text} />
        </TouchableOpacity>

        {userLocation && (
          <TouchableOpacity
            style={[styles.mapFabBtn, { backgroundColor: isDark ? '#1E293B' : '#FFFFFF' }]}
            onPress={centerOnUser}
            activeOpacity={0.8}
            accessibilityLabel="Centrar en mi ubicación"
          >
            <Ionicons name="locate" size={20} color={theme.primary} />
          </TouchableOpacity>
        )}
      </View>

      {/* Tarjeta flotante inferior con la parada seleccionada */}
      {activeStop && (
        <View
          style={[
            styles.previewCard,
            {
              backgroundColor: isDark ? '#1E293B' : '#FFFFFF',
              borderColor: isDark ? '#334155' : '#E2E8F0',
            },
          ]}
        >
          <View style={styles.previewHeader}>
            <View
              style={[
                styles.orderBadge,
                { backgroundColor: tieneGps(activeStop) ? '#0284C7' : '#D97706' },
              ]}
            >
              <Text style={styles.orderBadgeText}>
                #{activeStop.orden_visita > 0 ? activeStop.orden_visita : 1}
              </Text>
            </View>

            <View style={{ flex: 1 }}>
              <Text
                style={[styles.previewTitle, { color: theme.text }]}
                numberOfLines={1}
              >
                {activeStop.razon_social || activeStop.nombre_fantasia}
              </Text>
              <Text style={[styles.previewSub, { color: theme.textSecondary }]} numberOfLines={1}>
                {tieneGps(activeStop) ? (
                  activeDistance ? `A ${activeDistance}` : activeStop.direccion || 'Ubicación GPS registrada'
                ) : (
                  'Sin ubicación registrada'
                )}
              </Text>
            </View>

            <TouchableOpacity
              onPress={() => onSelectStop(activeStop)}
              style={styles.moreBtn}
              activeOpacity={0.7}
            >
              <Ionicons name="information-circle-outline" size={24} color={theme.primary} />
            </TouchableOpacity>
          </View>

          {/* Fila de Acciones rápidas en mapa */}
          <View style={styles.actionsRow}>
            {tieneGps(activeStop) ? (
              <TouchableOpacity
                style={[styles.mapNavBtn, { backgroundColor: '#38BDF8' }]}
                onPress={() => {
                  const url = `https://www.google.com/maps/search/?api=1&query=${activeStop.latitud},${activeStop.longitud}`;
                  Linking.openURL(url);
                }}
                activeOpacity={0.8}
              >
                <Ionicons name="navigate" size={15} color="#0F172A" />
                <Text style={styles.mapNavBtnText}>GPS</Text>
              </TouchableOpacity>
            ) : onOpenLocationModal ? (
              <TouchableOpacity
                style={[styles.mapNavBtn, { backgroundColor: '#F59E0B' }]}
                onPress={() => onOpenLocationModal(activeStop)}
                activeOpacity={0.8}
              >
                <Ionicons name="location-outline" size={15} color="#0F172A" />
                <Text style={styles.mapNavBtnText}>Fijar GPS</Text>
              </TouchableOpacity>
            ) : null}

            <TouchableOpacity
              style={[styles.visitActionBtn, { backgroundColor: theme.primary }]}
              onPress={() => onStartVisit(activeStop)}
              activeOpacity={0.85}
            >
              <Ionicons name="location" size={16} color="#FFFFFF" />
              <Text style={styles.visitActionBtnText}>Iniciar Visita</Text>
            </TouchableOpacity>
          </View>
        </View>
      )}

      {stops.length === 0 && (
        <View style={[styles.emptyOverlay, { backgroundColor: theme.card }]}>
          <Ionicons name="map-outline" size={40} color={theme.textMuted} />
          <Text style={[styles.emptyText, { color: theme.textSecondary }]}>
            No hay clientes en este filtro para mostrar en el mapa.
          </Text>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    width: '100%',
    position: 'relative',
  },
  map: {
    ...StyleSheet.absoluteFill,
    backgroundColor: 'transparent',
  },
  loadingBadge: {
    position: 'absolute',
    top: 14,
    alignSelf: 'center',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: 20,
    zIndex: 30,
    elevation: 4,
    shadowColor: '#000000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.15,
    shadowRadius: 4,
  },
  loadingBadgeText: {
    fontSize: 13,
    fontWeight: '600',
  },
  unmappedBanner: {
    position: 'absolute',
    top: 14,
    left: 14,
    right: 68,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#F59E0B',
    zIndex: 15,
    shadowColor: '#000000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.15,
    shadowRadius: 4,
    elevation: 3,
  },
  unmappedText: {
    fontSize: 12,
    fontWeight: '600',
    flex: 1,
  },
  fabControls: {
    position: 'absolute',
    right: 14,
    top: 14,
    gap: 10,
    zIndex: 20,
  },
  mapFabBtn: {
    width: 44,
    height: 44,
    borderRadius: 22,
    alignItems: 'center',
    justifyContent: 'center',
    shadowColor: '#000000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.2,
    shadowRadius: 4,
    elevation: 4,
  },
  previewCard: {
    position: 'absolute',
    bottom: 16,
    left: 16,
    right: 16,
    borderRadius: 16,
    borderWidth: 1,
    padding: 14,
    gap: 12,
    zIndex: 25,
    shadowColor: '#000000',
    shadowOffset: { width: 0, height: 4 },
    shadowOpacity: 0.2,
    shadowRadius: 8,
    elevation: 6,
  },
  previewHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  orderBadge: {
    width: 32,
    height: 32,
    borderRadius: 16,
    alignItems: 'center',
    justifyContent: 'center',
  },
  orderBadgeText: {
    color: '#FFFFFF',
    fontWeight: '700',
    fontSize: 14,
  },
  previewTitle: {
    fontSize: 16,
    fontWeight: '600',
  },
  previewSub: {
    fontSize: 13,
    marginTop: 2,
  },
  moreBtn: {
    padding: 4,
  },
  actionsRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  mapNavBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 5,
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: 10,
  },
  mapNavBtnText: {
    fontSize: 13,
    fontWeight: '600',
    color: '#0F172A',
  },
  visitActionBtn: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingVertical: 10,
    borderRadius: 10,
  },
  visitActionBtnText: {
    fontSize: 14,
    fontWeight: '600',
    color: '#FFFFFF',
  },
  emptyOverlay: {
    ...StyleSheet.absoluteFill,
    alignItems: 'center',
    justifyContent: 'center',
    padding: 32,
    gap: 12,
    zIndex: 10,
  },
  emptyText: {
    fontSize: 15,
    textAlign: 'center',
    fontWeight: '600',
  },
});
