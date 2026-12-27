// app/(vendedor)/index.tsx
import React, { useState, useCallback, useMemo } from 'react';
import {
  View,
  Text,
  StyleSheet,
  RefreshControl,
  TouchableOpacity,
  ActivityIndicator,
  FlatList,
  ScrollView,
  TextInput,
  Modal,
  Alert,
  Keyboard,
  KeyboardAvoidingView,
  Linking,
} from 'react-native';
import { useRouter } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { useMetas } from '@/hooks/useMetas';
import { Ionicons } from '@expo/vector-icons';
import { VisitCard, RouteStop, visitaTerminada } from '@/components/visita/VisitCard';
import { RouteMapView } from '@/components/visita/RouteMapView';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { InteliforceLogo } from '@/components/ui/InteliforceLogo';
import { JornadaGateBanner } from '@/components/ui/JornadaGateBanner';
import { useAuth } from '@/hooks/useAuth';
import { useAttendanceGuard } from '@/hooks/useAttendanceGuard';
import { useLocation } from '@/hooks/useLocation';
import { useOfflineQueue } from '@/hooks/useOfflineQueue';
import { useTheme } from '@/hooks/useTheme';
import { buscarClientes, useRutaHoy } from '@/hooks/useClientes';
import { useAbrirPedido } from '@/hooks/useAbrirPedido';
import { usePaquete } from '@/hooks/useCatalogo';
import { api } from '@/lib/api';
import { offlineDb } from '@/lib/offline/db';
import { formatDate, formatGS, formatTime } from '@/lib/format';
import { ThemeColors } from '@/constants/colors';

interface TargetsSummary {
  progress?: {
    meta_gs: number;
    venta_gs: number;
    pct_gs: number;
  };
}

function calculateDistanceM(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6371e3;
  const φ1 = (lat1 * Math.PI) / 180;
  const φ2 = (lat2 * Math.PI) / 180;
  const Δφ = ((lat2 - lat1) * Math.PI) / 180;
  const Δλ = ((lon2 - lon1) * Math.PI) / 180;
  const a =
    Math.sin(Δφ / 2) * Math.sin(Δφ / 2) +
    Math.cos(φ1) * Math.cos(φ2) * Math.sin(Δλ / 2) * Math.sin(Δλ / 2);
  const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  return Math.round(R * c);
}

function saludo(): string {
  const h = new Date().getHours();
  return h < 12 ? 'Buen día' : h < 19 ? 'Buenas tardes' : 'Buenas noches';
}

export default function VendedorDashboard() {
  const { user, logout } = useAuth();
  const { theme, isDark, toggleTheme } = useTheme();
  const styles = useMemo(() => getStyles(theme, isDark), [theme, isDark]);
  const router = useRouter();
  const { location, accuracy, requestFix, posicionActual, isLocating } = useLocation();
  const { isConnected, pendingCount, failedCount, isSyncing, triggerSync } = useOfflineQueue();
  const abrirPedido = useAbrirPedido();
  const { isJornadaActiva, guardAction, refetchAttendance } = useAttendanceGuard();

  const [viewMode, setViewMode] = useState<'list' | 'map'>('list');
  const [filter, setFilter] = useState<'all' | 'pending' | 'completed'>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [enBuscador, setEnBuscador] = useState(false);
  const buscando = enBuscador || searchQuery.length > 0;

  // Estado para la ficha interactiva del cliente en ruta
  const [selectedStop, setSelectedStop] = useState<RouteStop | null>(null);

  // Estado para el modal de actualización de ubicación GPS
  const [isLocationModalOpen, setIsLocationModalOpen] = useState(false);
  const [updatingLocation, setUpdatingLocation] = useState(false);
  const [updateMotivo, setUpdateMotivo] = useState('precision_gps');
  const [updateNotas, setUpdateNotas] = useState('');

  // Query Ruta del día
  const {
    data: routes = [],
    isLoading: loadingRoutes,
    isRefetching: refetchingRoutes,
    refetch: refetchRoutes,
  } = useRutaHoy();

  // Baja el paquete apenas entra, para que ya esté si más tarde se queda sin señal.
  usePaquete();

  // Query Metas
  const { data: metas, refetch: refetchTargets } = useMetas<TargetsSummary>();
  const targets = metas?.datos;

  const onRefresh = useCallback(async () => {
    await Promise.all([refetchRoutes(), refetchTargets(), refetchAttendance()]);
  }, [refetchRoutes, refetchTargets, refetchAttendance]);

  const metaGs = targets?.progress?.meta_gs || 0;
  const ventaGs = targets?.progress?.venta_gs || 0;
  const pct = metaGs > 0 ? Math.min(Math.round((ventaGs / metaGs) * 100), 100) : 0;

  // Métricas avanzadas de Pacing diario
  const today = new Date();
  const dayOfMonth = today.getDate();
  const daysInMonth = new Date(today.getFullYear(), today.getMonth() + 1, 0).getDate();
  const remainingDays = Math.max(1, daysInMonth - dayOfMonth);
  const expectedPacingPct = Math.round((dayOfMonth / daysInMonth) * 100);
  const actualPacingPct = pct;
  const pacingDiff = actualPacingPct - expectedPacingPct;
  const remainingTargetGs = Math.max(0, metaGs - ventaGs);
  const dailyRequiredGs = Math.round(remainingTargetGs / remainingDays);

  const completedCount = useMemo(
    () => routes.filter((r) => visitaTerminada(r.estado)).length,
    [routes]
  );
  const pendingRouteCount = useMemo(
    () => routes.filter((r) => !visitaTerminada(r.estado)).length,
    [routes]
  );

  const filteredRoutes = useMemo(() => {
    let list = routes;
    if (filter === 'pending') {
      list = routes.filter((r) => !visitaTerminada(r.estado));
    } else if (filter === 'completed') {
      list = routes.filter((r) => visitaTerminada(r.estado));
    }

    return buscarClientes(list, searchQuery);
  }, [routes, filter, searchQuery]);

  // Guardar nueva ubicación GPS con justificación
  const handleSaveLocation = async () => {
    if (!selectedStop) return;
    setUpdatingLocation(true);
    try {
      const loc = await posicionActual();
      if (!loc) {
        Alert.alert('Error GPS', 'No se pudo obtener la posición satelital actual.');
        setUpdatingLocation(false);
        return;
      }
      await api.put(`/customers/${selectedStop.customer_id}/location`, {
        lat: loc.latitude,
        lng: loc.longitude,
        motivo: updateMotivo,
        notas: updateNotas || undefined,
        accuracy: loc.accuracy,
      });

      setSelectedStop((prev) =>
        prev
          ? {
              ...prev,
              latitud: loc.latitude,
              longitud: loc.longitude,
            }
          : null
      );
      await refetchRoutes();
      setIsLocationModalOpen(false);
      Alert.alert(
        '¡Ubicación Actualizada!',
        `Nuevas coordenadas asignadas: ${loc.latitude.toFixed(5)}, ${loc.longitude.toFixed(5)}.`
      );
    } catch (err: any) {
      Alert.alert('Error', err?.message || 'No se pudo actualizar la ubicación.');
    } finally {
      setUpdatingLocation(false);
    }
  };

  // Distancia del cliente seleccionado respecto al vendedor
  const distanciaCliente = useMemo(() => {
    if (!selectedStop?.latitud || !selectedStop?.longitud || !location) return null;
    const d = calculateDistanceM(
      location.latitude,
      location.longitude,
      selectedStop.latitud,
      selectedStop.longitud
    );
    if (d < 1000) return `${d} m`;
    return `${(d / 1000).toFixed(1)} km`;
  }, [selectedStop, location]);

  const vacio = (
    <View style={styles.listContainer}>
      {loadingRoutes && routes.length === 0 ? (
              <View style={styles.centerLoading}>
                <ActivityIndicator size="large" color={theme.primary} />
              </View>
            ) : (
              <View style={styles.emptyContainer}>
                <Ionicons name="search-outline" size={38} color={theme.textMuted} />
                <Text style={styles.emptyTitle}>
                  {searchQuery.trim()
                    ? `Sin resultados para "${searchQuery}"`
                    : 'Sin clientes en este filtro'}
                </Text>
                {searchQuery.length > 0 && (
                  <TouchableOpacity
                    onPress={() => setSearchQuery('')}
                    style={styles.clearFilterBtn}
                    activeOpacity={0.8}
                  >
                    <Text style={styles.clearFilterBtnText}>Limpiar búsqueda</Text>
                  </TouchableOpacity>
                )}
              </View>
      )}
    </View>
  );

  return (
    <View style={styles.container}>
      {/* Top Bar */}
      <View style={styles.topBar}>
        <View style={styles.brandRow}>
          <InteliforceLogo size={36} />
          <View style={styles.brandTitleCol}>
            <Text style={styles.brandTitle}>Inteliforce</Text>
            <Text style={styles.brandSubtitle}>Casa Gonzalito</Text>
          </View>
        </View>

        <View style={styles.topRightActions}>
          <TouchableOpacity
            onPress={toggleTheme}
            style={styles.themeToggleButton}
            activeOpacity={0.8}
            accessibilityLabel="Cambiar tema claro/oscuro"
          >
            <Ionicons name={isDark ? 'sunny' : 'moon'} size={15} color={theme.primary} />
          </TouchableOpacity>

          <View style={styles.connectivityPill}>
            <View
              style={[
                styles.connectivityDot,
                { backgroundColor: isConnected ? theme.primary : theme.offline },
              ]}
            />
            <Text style={styles.connectivityText}>
              {isConnected ? 'Online' : 'Offline'}
            </Text>
          </View>
        </View>
      </View>

      {viewMode === 'list' ? (
        <FlatList
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode="on-drag"
          automaticallyAdjustKeyboardInsets
          data={filteredRoutes}
          keyExtractor={(item) => item.customer_id}
          initialNumToRender={6}
          windowSize={7}
          renderItem={({ item, index }) => (
            <View style={styles.listContainer}>
              <VisitCard
                stop={item}
                index={index}
                userLocation={location}
                onPress={() => {
                  // Sin esto, al volver de la visita el teclado se abre solo.
                  Keyboard.dismiss();
                  setSelectedStop(item);
                }}
              />
            </View>
          )}
          ListEmptyComponent={vacio}
          style={styles.scrollArea}
          contentContainerStyle={styles.scrollContent}
        refreshControl={
          <RefreshControl
            refreshing={refetchingRoutes}
            onRefresh={onRefresh}
            colors={[theme.primary]}
            tintColor={theme.primary}
          />
        }
        ListHeaderComponent={
        <>
        {/* Al buscar, el buscador y los resultados quedan arriba, libres del teclado. */}
        {!buscando && (
        <>
        {/* Welcome Greeting */}
        <View style={styles.greetingHeader}>
          <View style={styles.greetingContent}>
            <Text style={styles.greetingTitle}>¡{saludo()}, {user?.nombre || 'Vendedor'}!</Text>
            <Text style={styles.greetingSubtitle}>
              {routes.length} clientes en tu itinerario de hoy
            </Text>
          </View>
        </View>

        {/* Offline Sync Banner */}
        {pendingCount > 0 && (
          <View style={styles.offlineBannerWrapper}>
            <View style={styles.offlineBanner}>
              <View style={styles.offlineBannerLeft}>
                <Ionicons name="cloud-offline" size={20} color={theme.warning} />
                <View>
                  <Text style={styles.offlineBannerTitle}>
                    {pendingCount} registros pendientes
                  </Text>
                  <Text style={styles.offlineBannerSubtitle}>
                    Sincronización automática de Casa Gonzalito
                  </Text>
                </View>
              </View>

              <TouchableOpacity
                style={styles.subirBtn}
                onPress={triggerSync}
                disabled={isSyncing || !isConnected}
                activeOpacity={0.8}
              >
                {isSyncing ? (
                  <ActivityIndicator size="small" color={theme.primary} />
                ) : (
                  <>
                    <Text style={styles.subirBtnText}>Subir</Text>
                    <Ionicons name="arrow-up" size={13} color={theme.primary} />
                  </>
                )}
              </TouchableOpacity>
            </View>
          </View>
        )}

        {/* Commercial Gatekeeper Banner if attendance not started */}
        {!isJornadaActiva && (
          <View style={{ marginHorizontal: 16, marginBottom: 14 }}>
            <JornadaGateBanner />
          </View>
        )}

        <View style={{ marginHorizontal: 16, marginBottom: 14 }}>
          <Button
            title={failedCount > 0 ? `Mis pedidos (${failedCount} con problemas)` : 'Mis pedidos'}
            size="md"
            variant={failedCount > 0 ? 'warning' : 'secondary'}
            icon={<Ionicons name="receipt-outline" size={18} color={isDark ? '#002109' : '#FFFFFF'} />}
            onPress={() => router.push('/(vendedor)/pedido/enviados')}
          />
        </View>

        {/* Quota Progress Card & Vanguard Commercial Pacing */}
            <View style={styles.quotaSection}>
          <Card style={styles.quotaCard}>
            <View style={styles.quotaHeader}>
              <View style={{ flex: 1 }}>
                <Text style={styles.quotaTitle}>Facturación del mes</Text>
              </View>
              {metaGs > 0 && (
              <View
                style={[
                  styles.ritmoBadge,
                  {
                    backgroundColor:
                      pacingDiff >= 0
                        ? isDark ? '#064E3B' : '#D1FAE5'
                        : isDark ? '#78350F' : '#FEF3C7',
                  },
                ]}
              >
                <Ionicons
                  name={pacingDiff >= 0 ? 'trending-up' : 'trending-down'}
                  size={14}
                  color={pacingDiff >= 0 ? '#10B981' : '#F59E0B'}
                />
                <Text
                  style={[
                    styles.ritmoText,
                    { color: pacingDiff >= 0 ? '#10B981' : '#D97706' },
                  ]}
                >
                  {pacingDiff >= 0 ? `+${pacingDiff}% Adelantado` : `${pacingDiff}% Retrasado`}
                </Text>
              </View>
              )}
            </View>

            {/* Circular Ring + Financial Ledger Layout */}
            <View style={styles.progressRow}>
              <View style={[styles.ringContainer, metaGs <= 0 && { borderColor: theme.border }]}>
                <View style={styles.ringCenter}>
                  <Text style={styles.ringPct}>{metaGs > 0 ? `${pct}%` : '—'}</Text>
                  <Text style={[styles.ringLabel, { textAlign: 'center' }]} allowFontScaling={false}>AVANCE</Text>
                </View>
              </View>

              <View style={styles.ledgerContainer}>
                <Text style={styles.ledgerLabel}>
                  Facturado acumulado{metas?.guardado ? ` (a las ${formatTime(new Date(metas.guardado))} del ${formatDate(new Date(metas.guardado))})` : ''}
                </Text>
                <Text style={styles.ledgerAmount}>{targets?.progress ? formatGS(ventaGs) : '—'}</Text>
                <View style={styles.targetSubRow}>
                  <Text style={styles.targetLabel}>Meta del mes:</Text>
                  <Text style={styles.targetAmount}>{metaGs > 0 ? formatGS(metaGs) : targets?.progress ? 'sin cargar' : '—'}</Text>
                </View>
              </View>
            </View>

            {/* Barra Visual de Pacing */}
            <View style={styles.pacingBarWrapper}>
              <View style={styles.pacingBarTrack}>
                <View style={[styles.pacingBarFill, { width: `${pct}%` }]} />
              </View>
              <View style={styles.pacingLabelsRow}>
                <Text style={styles.pacingDayText}>
                  Día {dayOfMonth} de {daysInMonth} ({remainingDays} días restantes)
                </Text>
                {metaGs > 0 && <Text style={styles.pacingRunrateText}>Objetivo: {formatGS(dailyRequiredGs)}/día</Text>}
              </View>
            </View>

            {/* Botón hacia Dashboard Completo de Metas */}
            <TouchableOpacity
              style={styles.viewDetailedMetasBtn}
              onPress={() => router.push('/(vendedor)/metas')}
              activeOpacity={0.8}
            >
              <Text style={styles.viewDetailedMetasText}>Ver Desglose de Metas y Gráficos</Text>
              <Ionicons name="chevron-forward" size={15} color={theme.primary} />
            </TouchableOpacity>
          </Card>
        </View>

        </>
        )}

        {/* Route Section Header, Search & Filter Chips */}
        <View style={styles.routeHeaderSection}>
          <View style={styles.routeHeaderRow}>
            <View style={styles.routeTitleGroup}>
              <Text style={styles.routeSectionTitle}>Ruta de Hoy</Text>
              <View style={styles.clientCountChip}>
                <Text style={styles.clientCountText}>
                  {filteredRoutes.length !== routes.length
                    ? `${filteredRoutes.length} de ${routes.length}`
                    : `${routes.length} clientes`}
                </Text>
              </View>
            </View>

            {/* Segmented Control Lista / Mapa */}
            <View style={styles.viewModeToggle}>
              <TouchableOpacity
                style={[styles.viewModeBtn, styles.viewModeBtnActive]}
                onPress={() => setViewMode('list')}
                activeOpacity={0.8}
              >
                <Ionicons
                  name="list"
                  size={14}
                  color={isDark ? '#002109' : '#FFFFFF'}
                />
                <Text style={[styles.viewModeBtnText, styles.viewModeBtnTextActive]}>
                  Lista
                </Text>
              </TouchableOpacity>

              <TouchableOpacity
                style={styles.viewModeBtn}
                onPress={() => setViewMode('map')}
                activeOpacity={0.8}
              >
                <Ionicons
                  name="map"
                  size={14}
                  color={theme.textSecondary}
                />
                <Text style={styles.viewModeBtnText}>
                  Mapa
                </Text>
              </TouchableOpacity>
            </View>
          </View>

          {/* Buscador Multi-campo */}
          <View style={styles.searchBarContainer}>
            <Ionicons name="search-outline" size={18} color={theme.textMuted} style={styles.searchIcon} />
            <TextInput
              style={styles.searchInput}
              placeholder="Cliente, RUC, CI o código"
              placeholderTextColor={theme.textMuted}
              onFocus={() => setEnBuscador(true)}
              onBlur={() => setEnBuscador(false)}
              value={searchQuery}
              onChangeText={setSearchQuery}
              autoCapitalize="none"
              autoCorrect={false}
            />
            {searchQuery.length > 0 && (
              <TouchableOpacity onPress={() => setSearchQuery('')} style={styles.clearSearchBtn}>
                <Ionicons name="close-circle" size={18} color={theme.textMuted} />
              </TouchableOpacity>
            )}
          </View>

          {/* Filter Pills */}
          <View style={styles.filterPillsRow}>
            <TouchableOpacity
              style={[styles.filterPill, filter === 'all' && styles.filterPillActive]}
              onPress={() => setFilter('all')}
              activeOpacity={0.8}
            >
              <Text
                style={[styles.filterPillText, filter === 'all' && styles.filterPillTextActive]}
              >
                Todos ({routes.length})
              </Text>
            </TouchableOpacity>

            <TouchableOpacity
              style={[styles.filterPill, filter === 'pending' && styles.filterPillActive]}
              onPress={() => setFilter('pending')}
              activeOpacity={0.8}
            >
              <Text
                style={[styles.filterPillText, filter === 'pending' && styles.filterPillTextActive]}
              >
                Pendientes ({pendingRouteCount})
              </Text>
            </TouchableOpacity>

            <TouchableOpacity
              style={[styles.filterPill, filter === 'completed' && styles.filterPillActive]}
              onPress={() => setFilter('completed')}
              activeOpacity={0.8}
            >
              <Text
                style={[styles.filterPillText, filter === 'completed' && styles.filterPillTextActive]}
              >
                Completados ({completedCount})
              </Text>
            </TouchableOpacity>
          </View>
        </View>

        </>
        }
      />
    ) : (
        <View style={styles.mapScreenContainer}>
          {/* Header Bar para Mapa con toggle Lista/Mapa y filtros rápidos */}
          <View style={styles.mapTopBar}>
            <View style={styles.mapTopRow}>
              <View style={styles.routeTitleGroup}>
                <Text style={styles.routeSectionTitle}>Mapa de Ruta</Text>
                <View style={styles.clientCountChip}>
                  <Text style={styles.clientCountText}>
                    {filteredRoutes.length === 1 ? '1 cliente' : `${filteredRoutes.length} clientes`}
                  </Text>
                </View>
              </View>

              {/* Segmented Control Lista / Mapa */}
              <View style={styles.viewModeToggle}>
                <TouchableOpacity
                  style={styles.viewModeBtn}
                  onPress={() => setViewMode('list')}
                  activeOpacity={0.8}
                >
                  <Ionicons
                    name="list"
                    size={14}
                    color={theme.textSecondary}
                  />
                  <Text style={styles.viewModeBtnText}>
                    Lista
                  </Text>
                </TouchableOpacity>

                <TouchableOpacity
                  style={[styles.viewModeBtn, styles.viewModeBtnActive]}
                  onPress={() => setViewMode('map')}
                  activeOpacity={0.8}
                >
                  <Ionicons
                    name="map"
                    size={14}
                    color={isDark ? '#002109' : '#FFFFFF'}
                  />
                  <Text style={[styles.viewModeBtnText, styles.viewModeBtnTextActive]}>
                    Mapa
                  </Text>
                </TouchableOpacity>
              </View>
            </View>

            {/* Filter Pills rápidos sobre el mapa */}
            <View style={[styles.filterPillsRow, { marginBottom: 2 }]}>
              <TouchableOpacity
                style={[styles.filterPill, filter === 'all' && styles.filterPillActive]}
                onPress={() => setFilter('all')}
                activeOpacity={0.8}
              >
                <Text style={[styles.filterPillText, filter === 'all' && styles.filterPillTextActive]}>
                  Todos ({routes.length})
                </Text>
              </TouchableOpacity>

              <TouchableOpacity
                style={[styles.filterPill, filter === 'pending' && styles.filterPillActive]}
                onPress={() => setFilter('pending')}
                activeOpacity={0.8}
              >
                <Text style={[styles.filterPillText, filter === 'pending' && styles.filterPillTextActive]}>
                  Pendientes ({routes.filter((r) => !visitaTerminada(r.estado)).length})
                </Text>
              </TouchableOpacity>

              <TouchableOpacity
                style={[styles.filterPill, filter === 'completed' && styles.filterPillActive]}
                onPress={() => setFilter('completed')}
                activeOpacity={0.8}
              >
                <Text style={[styles.filterPillText, filter === 'completed' && styles.filterPillTextActive]}>
                  Completados ({completedCount})
                </Text>
              </TouchableOpacity>
            </View>
            {searchQuery.trim() !== '' && (
              <TouchableOpacity
                style={[styles.filterPill, { alignSelf: 'flex-start', marginTop: -4 }]}
                onPress={() => setSearchQuery('')}
                accessibilityLabel="Quitar la búsqueda"
                activeOpacity={0.8}
              >
                <Text style={styles.filterPillText}>Buscando «{searchQuery.trim()}»  ✕</Text>
              </TouchableOpacity>
            )}
          </View>

          {/* El componente MapView interactivo sin interferencia de ScrollView */}
          <RouteMapView
            stops={filteredRoutes}
            userLocation={location}
            onSelectStop={(stop) => setSelectedStop(stop)}
            onOpenLocationModal={(stop) => {
              setSelectedStop(stop);
              setIsLocationModalOpen(true);
            }}
            onStartVisit={(stop) => {
              guardAction(() => {
                setSelectedStop(null);
                router.push({
                  pathname: '/(vendedor)/visita/[id]',
                  params: { id: stop.customer_id, razon_social: stop.razon_social },
                });
              });
            }}
          />
        </View>
      )}

      {/* ── MODAL FICHA INTERACTIVA DE RUTA Y KPIS DEL CLIENTE ──────────────── */}
      <Modal
        visible={Boolean(selectedStop)}
        animationType="slide"
        transparent={true}
        onRequestClose={() => (isLocationModalOpen ? setIsLocationModalOpen(false) : setSelectedStop(null))}
      >
        {/* Una sola ventana para la ficha y el GPS: iPhone no abre una segunda encima de la primera. */}
        {isLocationModalOpen ? (
        <KeyboardAvoidingView behavior="padding" style={styles.modalOverlay}>
          <View style={[styles.locationModalBox, { backgroundColor: isDark ? '#1E293B' : '#FFFFFF' }]}>
            <ScrollView keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false}>
            <View style={styles.locationModalHeader}>
              <View>
                <Text style={[styles.locationModalTitle, { color: theme.text }]}>
                  Actualizar Coordenadas GPS
                </Text>
                <Text style={[styles.locationModalSub, { color: theme.textMuted }]}>
                  {selectedStop?.razon_social || selectedStop?.nombre_fantasia}
                </Text>
              </View>
              <TouchableOpacity onPress={() => setIsLocationModalOpen(false)}>
                <Ionicons name="close" size={22} color={theme.textMuted} />
              </TouchableOpacity>
            </View>

            {/* GPS Fix actual */}
            <View style={[styles.gpsFixBox, { backgroundColor: isDark ? '#0F172A' : '#F1F5F9' }]}>
              <Ionicons
                name="pin"
                size={18}
                color={accuracy !== null && accuracy <= 50 ? '#10B981' : '#F59E0B'}
              />
              <View style={{ flex: 1 }}>
                <Text style={[styles.gpsFixTitle, { color: theme.text }]}>
                  {location
                    ? `${location.latitude.toFixed(5)}, ${location.longitude.toFixed(5)}`
                    : 'Obteniendo GPS...'}
                </Text>
                <Text style={[styles.gpsFixAccuracy, { color: theme.textMuted }]}>
                  {accuracy !== null ? `Precisión satelital: ±${Math.round(accuracy)} metros` : 'Todavía sin señal de GPS'}
                </Text>
              </View>
              <TouchableOpacity onPress={() => requestFix()} disabled={isLocating}>
                {isLocating ? (
                  <ActivityIndicator size="small" color={theme.primary} />
                ) : (
                  <Ionicons name="refresh" size={18} color={theme.primary} />
                )}
              </TouchableOpacity>
            </View>

            {/* Selector de Motivo */}
            <Text style={[styles.motivoLabel, { color: theme.textSecondary }]}>
              MOTIVO DE LA ACTUALIZACIÓN (REQUERIDO):
            </Text>
            <View style={styles.motivoOptionsContainer}>
              {[
                { id: 'precision_gps', label: 'Corrección de precisión GPS anterior' },
                { id: 'cambio_local', label: 'Cliente cambió de local comercial' },
                { id: 'deposito_alternativo', label: 'Nuevo punto de descarga / depósito' },
                { id: 'sucursal', label: 'Nueva sucursal del cliente' },
                { id: 'otro', label: 'Otro motivo operativo' },
              ].map((m) => (
                <TouchableOpacity
                  key={m.id}
                  style={[
                    styles.motivoRow,
                    updateMotivo === m.id && {
                      backgroundColor: isDark ? '#064E3B' : '#D1FAE5',
                      borderColor: '#10B981',
                    },
                  ]}
                  onPress={() => setUpdateMotivo(m.id)}
                  activeOpacity={0.7}
                >
                  <Ionicons
                    name={updateMotivo === m.id ? 'radio-button-on' : 'radio-button-off'}
                    size={16}
                    color={updateMotivo === m.id ? '#10B981' : theme.textMuted}
                  />
                  <Text
                    style={[
                      styles.motivoText,
                      { color: updateMotivo === m.id ? (isDark ? '#FFFFFF' : '#064E3B') : theme.text },
                    ]}
                  >
                    {m.label}
                  </Text>
                </TouchableOpacity>
              ))}
            </View>

            {/* Campo de Notas */}
            <Text style={[styles.motivoLabel, { color: theme.textSecondary, marginTop: 10 }]}>
              OBSERVACIONES O JUSTIFICACIÓN:
            </Text>
            <TextInput
              style={[
                styles.motivoInput,
                {
                  backgroundColor: isDark ? '#0F172A' : '#F8FAFC',
                  color: theme.text,
                  borderColor: theme.border,
                },
              ]}
              placeholder="Ej: Local nuevo frente a la plaza principal..."
              placeholderTextColor={theme.textMuted}
              value={updateNotas}
              onChangeText={setUpdateNotas}
              multiline
              numberOfLines={2}
            />

            {/* Botón Guardar */}
            <Button
              title="Guardar Coordenadas GPS"
              size="lg"
              variant="primary"
              loading={updatingLocation}
              onPress={handleSaveLocation}
              icon={<Ionicons name="checkmark-done" size={20} color={isDark ? '#002109' : '#FFFFFF'} />}
              style={{ marginTop: 14 }}
            />
            </ScrollView>
          </View>
        </KeyboardAvoidingView>
        ) : (
        <View style={styles.modalOverlay}>
          <View style={[styles.sheetContainer, { backgroundColor: isDark ? '#1E293B' : '#FFFFFF' }]}>
            {/* Header del Sheet */}
            <View style={styles.sheetHeader}>
              <View style={{ flex: 1 }}>
                <Text style={[styles.sheetFantasia, { color: theme.text }]} numberOfLines={1}>
                  {selectedStop?.razon_social || selectedStop?.nombre_fantasia}
                </Text>
                {selectedStop?.nombre_fantasia && selectedStop?.nombre_fantasia !== selectedStop?.razon_social && (
                  <Text style={[styles.sheetRazonSocial, { color: theme.textSecondary }]} numberOfLines={1}>
                    {selectedStop.nombre_fantasia}
                  </Text>
                )}
                <Text style={[styles.sheetDocText, { color: theme.textMuted }]}>
                  {selectedStop?.ruc ? `RUC: ${selectedStop.ruc}` : selectedStop?.ci ? `CI: ${selectedStop.ci}` : ''}
                  {selectedStop?.codigo_interno ? ` • Cód: ${selectedStop.codigo_interno}` : ''}
                </Text>
              </View>

              <TouchableOpacity
                onPress={() => setSelectedStop(null)}
                style={styles.sheetCloseBtn}
                activeOpacity={0.7}
              >
                <Ionicons name="close-circle" size={26} color={theme.textMuted} />
              </TouchableOpacity>
            </View>

            <ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" automaticallyAdjustKeyboardInsets contentContainerStyle={styles.sheetScrollContent}>
              {/* Semáforo Financiero y KPIs del Cliente */}
              <View style={[styles.kpisContainer, { backgroundColor: isDark ? '#0F172A' : '#F8FAFC' }]}>
                <View style={styles.kpiCol}>
                  <Text style={[styles.kpiLabelText, { color: theme.textMuted }]}>DISPONIBLE</Text>
                  <Text style={[styles.kpiDispoVal, { color: isDark ? '#10B981' : '#047857' }]}>
                    {formatGS(selectedStop?.saldo_disponible ?? 0)}
                  </Text>
                </View>

                <View style={styles.kpiCol}>
                  <Text style={[styles.kpiLabelText, { color: theme.textMuted }]}>LÍMITE TOTAL</Text>
                  <Text style={[styles.kpiNumVal, { color: theme.text }]}>
                    {formatGS(selectedStop?.credito_limite ?? 0)}
                  </Text>
                </View>

                <View style={styles.kpiCol}>
                  <Text style={[styles.kpiLabelText, { color: theme.textMuted }]}>DEUDA PENDIENTE</Text>
                  <Text
                    style={[
                      styles.kpiNumVal,
                      { color: (selectedStop?.documentos_vencidos ?? 0) > 0 ? '#EF4444' : theme.text },
                    ]}
                  >
                    {formatGS(selectedStop?.deuda_pendiente ?? 0)}
                  </Text>
                </View>
              </View>

              {/* Alerta de Documentos Vencidos */}
              {selectedStop?.documentos_vencidos && selectedStop.documentos_vencidos > 0 ? (
                <View
                  style={[
                    styles.alertVencidoBox,
                    { backgroundColor: isDark ? '#450A0A' : '#FEE2E2', borderColor: '#EF4444' },
                  ]}
                >
                  <Ionicons name="warning" size={18} color="#EF4444" />
                  <Text style={[styles.alertVencidoText, { color: '#EF4444' }]}>
                    Cliente con {selectedStop.documentos_vencidos} factura(s) en mora. Cobro prioritario.
                  </Text>
                </View>
              ) : null}

              {/* Sección de Ubicación y Coordenadas GPS */}
              <View
                style={[
                  styles.locationCard,
                  { backgroundColor: isDark ? '#0F172A' : '#F8FAFC', borderColor: theme.border },
                ]}
              >
                <View style={styles.locationHeaderRow}>
                  <View style={styles.locationHeaderLeft}>
                    <Ionicons
                      name={selectedStop?.latitud ? 'navigate-circle' : 'location'}
                      size={20}
                      color={selectedStop?.latitud ? '#10B981' : '#F59E0B'}
                    />
                    <View>
                      <Text style={[styles.locationCardTitle, { color: theme.text }]}>
                        {selectedStop?.latitud ? 'Ubicación Satelital Verificada' : 'Sin Coordenadas GPS'}
                      </Text>
                      <Text style={[styles.locationCardSub, { color: theme.textMuted }]}>
                        {selectedStop?.latitud && selectedStop?.longitud
                          ? `${selectedStop.latitud.toFixed(5)}, ${selectedStop.longitud.toFixed(5)}${
                              distanciaCliente ? ` • A ${distanciaCliente}` : ''
                            }`
                          : 'Se recomienda capturar la ubicación en local'}
                      </Text>
                    </View>
                  </View>
                </View>

                {selectedStop?.direccion ? (
                  <Text style={[styles.sheetAddress, { color: theme.textSecondary }]}>
                    {selectedStop.direccion}
                  </Text>
                ) : null}

                {/* Acciones de Mapa y Actualización */}
                <View style={styles.locationBtnsRow}>
                  {selectedStop?.latitud && selectedStop?.longitud ? (
                    <TouchableOpacity
                      style={[styles.mapOpenBtn, { backgroundColor: '#38BDF8' }]}
                      onPress={() => {
                        const url = `https://www.google.com/maps/search/?api=1&query=${selectedStop.latitud},${selectedStop.longitud}`;
                        Linking.openURL(url);
                      }}
                      activeOpacity={0.8}
                    >
                      <Ionicons name="map" size={15} color="#0F172A" />
                      <Text style={styles.mapOpenBtnText}>Ver en mapa</Text>
                    </TouchableOpacity>
                  ) : null}

                  <TouchableOpacity
                    style={[styles.updateGpsBtn, { borderColor: theme.primary }]}
                    onPress={() => setIsLocationModalOpen(true)}
                    activeOpacity={0.8}
                  >
                    <Ionicons name="locate" size={15} color={theme.primary} />
                    <Text style={[styles.updateGpsBtnText, { color: theme.primary }]}>
                      Actualizar GPS
                    </Text>
                  </TouchableOpacity>
                </View>
              </View>

              {/* Botones de Acción de Campo */}
              <View style={styles.sheetActionsContainer}>
                {/* Botón Visita Oficial */}
                <Button
                  title={selectedStop?.estado === 'abierta' ? 'Continuar Visita' : 'Iniciar Visita en Local'}
                  size="lg"
                  variant="primary"
                  icon={<Ionicons name="location" size={20} color={isDark ? '#002109' : '#FFFFFF'} />}
                  onPress={() => {
                    const stop = selectedStop;
                    if (!stop) return;
                    guardAction(() => {
                      setSelectedStop(null);
                      router.push({
                        pathname: '/(vendedor)/visita/[id]',
                        params: { id: stop.customer_id, razon_social: stop.razon_social },
                      });
                    });
                  }}
                  style={{ width: '100%' }}
                />

                {/* Botón Simulación / Probar Pedido (Sin Afectar ERP) */}
                <TouchableOpacity
                  style={[
                    styles.simulationBtn,
                    { backgroundColor: isDark ? '#1E3A8A' : '#EFF6FF', borderColor: '#3B82F6' },
                  ]}
                  onPress={() => {
                    const stop = selectedStop;
                    if (!stop) return;
                    setSelectedStop(null);
                    abrirPedido(stop.customer_id, stop.razon_social || stop.nombre_fantasia || 'Cliente', [], 'simulacion');
                  }}
                  activeOpacity={0.8}
                >
                  <Ionicons name="cart-outline" size={18} color="#3B82F6" />
                  <View style={{ flex: 1 }}>
                    <Text style={[styles.simulationBtnTitle, { color: '#3B82F6' }]}>
                      Modo Simulación / Probar Pedido
                    </Text>
                    <Text style={styles.simulationBtnSub}>
                      Explorar catálogo, agregar ítems y calcular sin emitir al ERP
                    </Text>
                  </View>
                  <Ionicons name="chevron-forward" size={16} color="#3B82F6" />
                </TouchableOpacity>

                {/* Ficha 360 Completa */}
                <Button
                  title="Ver Ficha 360 Completa"
                  size="md"
                  variant="secondary"
                  icon={<Ionicons name="pie-chart-outline" size={18} color={isDark ? '#002109' : '#FFFFFF'} />}
                  onPress={() => {
                    const stop = selectedStop;
                    if (!stop) return;
                    setSelectedStop(null);
                    router.push({
                      pathname: '/(vendedor)/clientes/[id]',
                      params: { id: stop.customer_id, razon_social: stop.razon_social },
                    });
                  }}
                  style={{ width: '100%' }}
                />

                {/* Contacto Directo */}
                <View style={styles.sheetContactRow}>
                  {selectedStop?.telefono ? (
                    <>
                      <TouchableOpacity
                        style={[styles.sheetContactBtn, { backgroundColor: '#10B981' }]}
                        onPress={() => Linking.openURL(`tel:${selectedStop.telefono}`)}
                        activeOpacity={0.8}
                      >
                        <Ionicons name="call" size={15} color="#FFFFFF" />
                        <Text style={styles.sheetContactBtnText}>Llamar</Text>
                      </TouchableOpacity>

                      <TouchableOpacity
                        style={[styles.sheetContactBtn, { backgroundColor: '#25D366' }]}
                        onPress={() => {
                          let clean = (selectedStop.telefono || '').replace(/[^\d]/g, '');
                          if (!clean.startsWith('595')) {
                            if (clean.startsWith('0')) clean = clean.substring(1);
                            clean = `595${clean}`;
                          }
                          Linking.openURL(`whatsapp://send?phone=${clean}`);
                        }}
                        activeOpacity={0.8}
                      >
                        <Ionicons name="logo-whatsapp" size={15} color="#FFFFFF" />
                        <Text style={styles.sheetContactBtnText}>WhatsApp</Text>
                      </TouchableOpacity>
                    </>
                  ) : null}
                </View>
              </View>
            </ScrollView>
          </View>
        </View>
        )}
      </Modal>
    </View>
  );
}

const getStyles = (theme: ThemeColors, isDark: boolean) =>
  StyleSheet.create({
    container: {
      flex: 1,
      backgroundColor: theme.background,
    },
    topBar: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      paddingHorizontal: 16,
      paddingTop: 12,
      paddingBottom: 10,
      backgroundColor: theme.card,
      borderBottomWidth: 1,
      borderBottomColor: theme.border,
    },
    brandRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 10,
    },
    brandTitleCol: {
      justifyContent: 'center',
    },
    brandTitle: {
      fontSize: 18,
      fontWeight: '700',
      color: theme.text,
      letterSpacing: -0.3,
    },
    brandSubtitle: {
      fontSize: 12,
      fontWeight: '600',
      color: theme.textSecondary,
      letterSpacing: 0.2,
    },
    topRightActions: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
    },
    themeToggleButton: {
      width: 34,
      height: 34,
      borderRadius: 17,
      justifyContent: 'center',
      alignItems: 'center',
      borderWidth: 1,
      borderColor: theme.border,
      backgroundColor: isDark ? '#1E293B' : '#EAEDFF',
    },
    connectivityPill: {
      flexDirection: 'row',
      alignItems: 'center',
      paddingHorizontal: 10,
      paddingVertical: 4,
      borderRadius: 20,
      backgroundColor: isDark ? '#1E293B' : '#EAEDFF',
      gap: 6,
    },
    connectivityDot: {
      width: 6,
      height: 6,
      borderRadius: 3,
    },
    connectivityText: {
      fontSize: 13,
      fontWeight: '600',
      color: theme.text,
    },
    scrollArea: {
      flex: 1,
    },
    scrollContent: {
      paddingBottom: 40,
    },
    greetingHeader: {
      paddingHorizontal: 16,
      paddingTop: 16,
      paddingBottom: 6,
    },
    greetingContent: {
      flex: 1,
    },
    greetingTitle: {
      fontSize: 22,
      fontWeight: '700',
      color: theme.text,
      letterSpacing: -0.4,
    },
    greetingSubtitle: {
      fontSize: 14,
      color: theme.textSecondary,
      marginTop: 2,
    },
    offlineBannerWrapper: {
      paddingHorizontal: 16,
      marginTop: 8,
    },
    offlineBanner: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      paddingHorizontal: 14,
      paddingVertical: 10,
      borderRadius: 12,
      backgroundColor: isDark ? '#3D2A00' : '#FEF3C7',
      borderWidth: 1,
      borderColor: isDark ? '#6B4E00' : '#FDE68A',
    },
    offlineBannerLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 10,
      flex: 1,
    },
    offlineBannerTitle: {
      fontSize: 14,
      fontWeight: '600',
      color: isDark ? '#FDE68A' : '#92400E',
    },
    offlineBannerSubtitle: {
      fontSize: 12,
      color: isDark ? '#D97706' : '#B45309',
      marginTop: 1,
    },
    subirBtn: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 4,
      paddingHorizontal: 10,
      paddingVertical: 6,
      borderRadius: 8,
      backgroundColor: isDark ? '#1E293B' : '#FFFFFF',
      borderWidth: 1,
      borderColor: theme.primary,
    },
    subirBtnText: {
      fontSize: 13,
      fontWeight: '600',
      color: theme.primary,
    },
    quotaSection: {
      paddingHorizontal: 16,
      marginTop: 12,
    },
    quotaCard: {
      padding: 16,
      borderRadius: 16,
      backgroundColor: theme.card,
      borderColor: theme.border,
      borderWidth: 1,
    },
    quotaHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'flex-start',
      gap: 8,
      marginBottom: 12,
    },
    quotaTag: {
      fontSize: 12,
      fontWeight: '700',
      color: theme.primary,
      letterSpacing: 0.3,
    },
    quotaTitle: {
      fontSize: 16,
      fontWeight: '700',
      color: theme.text,
      marginTop: 2,
    },
    ritmoBadge: {
      flexDirection: 'row',
      alignItems: 'center',
      paddingHorizontal: 8,
      paddingVertical: 4,
      borderRadius: 12,
      gap: 4,
    },
    ritmoText: {
      fontSize: 12,
      fontWeight: '700',
    },
    progressRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 16,
    },
    ringContainer: {
      width: 76,
      height: 76,
      borderRadius: 38,
      borderWidth: 5,
      borderColor: theme.primary,
      justifyContent: 'center',
      alignItems: 'center',
      backgroundColor: isDark ? '#0F172A' : '#F1F5F9',
    },
    ringCenter: {
      alignItems: 'center',
    },
    ringPct: {
      fontSize: 18,
      fontWeight: '700',
      color: theme.text,
    },
    ringLabel: {
      fontSize: 12,
      fontWeight: '700',
      color: theme.primary,
      letterSpacing: 0.3,
    },
    ledgerContainer: {
      flex: 1,
    },
    ledgerLabel: {
      fontSize: 12,
      fontWeight: '600',
      color: theme.textSecondary,
    },
    ledgerAmount: {
      fontSize: 20,
      fontWeight: '700',
      color: theme.primary,
      marginTop: 2,
    },
    targetSubRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 4,
      marginTop: 2,
    },
    targetLabel: {
      fontSize: 13,
      color: theme.textMuted,
    },
    targetAmount: {
      fontSize: 13,
      fontWeight: '600',
      color: theme.textSecondary,
    },
    pacingBarWrapper: {
      marginTop: 14,
    },
    pacingBarTrack: {
      height: 6,
      borderRadius: 3,
      backgroundColor: isDark ? '#0F172A' : '#E2E8F0',
      overflow: 'hidden',
    },
    pacingBarFill: {
      height: '100%',
      borderRadius: 3,
      backgroundColor: theme.primary,
    },
    pacingLabelsRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      marginTop: 6,
    },
    pacingDayText: {
      fontSize: 12,
      fontWeight: '600',
      color: theme.textMuted,
    },
    pacingRunrateText: {
      fontSize: 12,
      fontWeight: '600',
      color: theme.textSecondary,
    },
    viewDetailedMetasBtn: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      paddingVertical: 10,
      marginTop: 12,
      borderTopWidth: 1,
      borderTopColor: theme.border,
      gap: 4,
    },
    viewDetailedMetasText: {
      fontSize: 13,
      fontWeight: '700',
      color: theme.primary,
    },
    routeHeaderSection: {
      paddingHorizontal: 16,
      marginTop: 18,
    },
    routeHeaderRow: {
      flexDirection: 'row',
      flexWrap: 'wrap', // con la letra del teléfono agrandada, Lista/Mapa pasa abajo en vez de salirse
      rowGap: 8,
      justifyContent: 'space-between',
      alignItems: 'center',
      marginBottom: 10,
    },
    routeTitleGroup: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
    },
    routeSectionTitle: {
      fontSize: 18,
      fontWeight: '700',
      color: theme.text,
    },
    clientCountChip: {
      paddingHorizontal: 8,
      paddingVertical: 2,
      borderRadius: 10,
      backgroundColor: isDark ? '#1E293B' : '#E2E8F0',
    },
    clientCountText: {
      fontSize: 12,
      fontWeight: '600',
      color: theme.textSecondary,
    },
    viewModeToggle: {
      flexDirection: 'row',
      backgroundColor: isDark ? '#1E293B' : '#E2E8F0',
      borderRadius: 10,
      padding: 3,
      gap: 2,
    },
    viewModeBtn: {
      flexDirection: 'row',
      alignItems: 'center',
      paddingHorizontal: 10,
      paddingVertical: 5,
      borderRadius: 8,
      gap: 5,
    },
    viewModeBtnActive: {
      backgroundColor: theme.primary,
    },
    viewModeBtnText: {
      fontSize: 13,
      fontWeight: '600',
      color: theme.textSecondary,
    },
    viewModeBtnTextActive: {
      color: isDark ? '#002109' : '#FFFFFF',
      fontWeight: '700',
    },
    mapScreenContainer: {
      flex: 1,
      backgroundColor: theme.background,
    },
    mapTopBar: {
      paddingHorizontal: 16,
      paddingTop: 10,
      paddingBottom: 8,
      backgroundColor: theme.card,
      borderBottomWidth: 1,
      borderBottomColor: theme.border,
      gap: 10,
    },
    mapTopRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
    },
    searchBarContainer: {
      flexDirection: 'row',
      alignItems: 'center',
      paddingHorizontal: 12,
      minHeight: 42,
      borderRadius: 10,
      backgroundColor: theme.card,
      borderWidth: 1,
      borderColor: theme.border,
      marginBottom: 10,
    },
    searchIcon: {
      marginRight: 8,
    },
    searchInput: {
      flex: 1,
      paddingVertical: 0, // el relleno propio de Android lo dejaba más alto que su casillero y trababa el desplazamiento
      fontSize: 14,
      color: theme.text,
    },
    clearSearchBtn: {
      padding: 4,
    },
    filterPillsRow: {
      flexDirection: 'row',
      paddingBottom: 12,
      flexWrap: 'wrap',
      gap: 6,
    },
    filterPill: {
      paddingHorizontal: 10,
      paddingVertical: 6,
      borderRadius: 20,
      backgroundColor: isDark ? '#1E293B' : '#F1F5F9',
      borderWidth: 1,
      borderColor: theme.border,
    },
    filterPillActive: {
      backgroundColor: theme.primary,
      borderColor: theme.primary,
    },
    filterPillText: {
      fontSize: 13,
      fontWeight: '600',
      color: theme.textSecondary,
    },
    filterPillTextActive: {
      color: isDark ? '#002109' : '#FFFFFF',
    },
    listContainer: {
      paddingHorizontal: 16,
      marginTop: 0,
      gap: 10,
    },
    centerLoading: {
      paddingVertical: 40,
      alignItems: 'center',
    },
    emptyContainer: {
      paddingVertical: 40,
      alignItems: 'center',
      gap: 8,
    },
    emptyTitle: {
      fontSize: 15,
      fontWeight: '600',
      color: theme.textMuted,
      textAlign: 'center',
    },
    clearFilterBtn: {
      marginTop: 6,
      paddingHorizontal: 12,
      paddingVertical: 6,
      borderRadius: 8,
      backgroundColor: isDark ? '#1E293B' : '#E2E8F0',
    },
    clearFilterBtnText: {
      fontSize: 13,
      fontWeight: '600',
      color: theme.primary,
    },
    // Estilos de los Modales
    modalOverlay: {
      flex: 1,
      backgroundColor: 'rgba(0,0,0,0.6)',
      justifyContent: 'flex-end',
    },
    sheetContainer: {
      borderTopLeftRadius: 24,
      borderTopRightRadius: 24,
      maxHeight: '85%',
      paddingTop: 16,
    },
    sheetHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'flex-start',
      paddingHorizontal: 20,
      paddingBottom: 14,
      borderBottomWidth: 1,
      borderBottomColor: theme.border,
    },
    sheetFantasia: {
      fontSize: 19,
      fontWeight: '700',
      letterSpacing: -0.3,
    },
    sheetRazonSocial: {
      fontSize: 14,
      fontWeight: '600',
      marginTop: 1,
    },
    sheetDocText: {
      fontSize: 13,
      fontWeight: '600',
      marginTop: 3,
    },
    sheetCloseBtn: {
      padding: 4,
    },
    sheetScrollContent: {
      padding: 20,
      gap: 14,
    },
    kpisContainer: {
      flexDirection: 'row',
      padding: 12,
      borderRadius: 14,
      justifyContent: 'space-between',
    },
    kpiCol: {
      flex: 1,
      alignItems: 'center',
    },
    kpiLabelText: {
      fontSize: 12,
      fontWeight: '700',
      letterSpacing: 0.3,
    },
    kpiDispoVal: {
      fontSize: 16,
      fontWeight: '700',
      marginTop: 2,
    },
    kpiNumVal: {
      fontSize: 14,
      fontWeight: '700',
      marginTop: 2,
    },
    alertVencidoBox: {
      flexDirection: 'row',
      alignItems: 'center',
      padding: 10,
      borderRadius: 10,
      borderWidth: 1,
      gap: 8,
    },
    alertVencidoText: {
      fontSize: 13,
      fontWeight: '600',
      flex: 1,
    },
    locationCard: {
      padding: 14,
      borderRadius: 14,
      borderWidth: 1,
      gap: 8,
    },
    locationHeaderRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
    },
    locationHeaderLeft: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
      flex: 1,
    },
    locationCardTitle: {
      fontSize: 14,
      fontWeight: '700',
    },
    locationCardSub: {
      fontSize: 12,
      marginTop: 1,
    },
    sheetAddress: {
      fontSize: 13,
      marginTop: 2,
    },
    locationBtnsRow: {
      flexDirection: 'row',
      gap: 8,
      marginTop: 6,
    },
    mapOpenBtn: {
      flex: 1,
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      paddingVertical: 8,
      borderRadius: 8,
      gap: 6,
    },
    mapOpenBtnText: {
      fontSize: 13,
      fontWeight: '700',
      color: '#0F172A',
    },
    updateGpsBtn: {
      flex: 1,
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      paddingVertical: 8,
      borderRadius: 8,
      borderWidth: 1,
      gap: 6,
    },
    updateGpsBtnText: {
      fontSize: 13,
      fontWeight: '700',
    },
    sheetActionsContainer: {
      gap: 10,
      marginTop: 4,
    },
    simulationBtn: {
      flexDirection: 'row',
      alignItems: 'center',
      padding: 12,
      borderRadius: 12,
      borderWidth: 1,
      gap: 10,
    },
    simulationBtnTitle: {
      fontSize: 14,
      fontWeight: '700',
    },
    simulationBtnSub: {
      fontSize: 12,
      color: '#64748B',
      marginTop: 1,
    },
    sheetContactRow: {
      flexDirection: 'row',
      gap: 10,
    },
    sheetContactBtn: {
      flex: 1,
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      paddingVertical: 10,
      borderRadius: 10,
      gap: 6,
    },
    sheetContactBtnText: {
      fontSize: 14,
      fontWeight: '700',
      color: '#FFFFFF',
    },
    // Estilos Modal Actualizar Ubicación
    locationModalBox: {
      marginHorizontal: 16,
      marginBottom: 30,
      marginTop: 48,
      flexShrink: 1, // en pantallas chicas o con el teclado abierto, se desplaza por dentro
      borderRadius: 20,
      padding: 20,
    },
    locationModalHeader: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'flex-start',
      marginBottom: 12,
    },
    locationModalTitle: {
      fontSize: 17,
      fontWeight: '700',
    },
    locationModalSub: {
      fontSize: 13,
      marginTop: 2,
    },
    gpsFixBox: {
      flexDirection: 'row',
      alignItems: 'center',
      padding: 12,
      borderRadius: 12,
      gap: 10,
      marginBottom: 14,
    },
    gpsFixTitle: {
      fontSize: 14,
      fontWeight: '700',
    },
    gpsFixAccuracy: {
      fontSize: 12,
      marginTop: 1,
    },
    motivoLabel: {
      fontSize: 12,
      fontWeight: '700',
      letterSpacing: 0.3,
      marginBottom: 8,
    },
    motivoOptionsContainer: {
      gap: 6,
    },
    motivoRow: {
      flexDirection: 'row',
      alignItems: 'center',
      padding: 10,
      borderRadius: 10,
      borderWidth: 1,
      borderColor: 'transparent',
      gap: 8,
    },
    motivoText: {
      fontSize: 13,
      fontWeight: '600',
      flex: 1,
    },
    motivoInput: {
      borderRadius: 10,
      borderWidth: 1,
      padding: 10,
      fontSize: 13,
      textAlignVertical: 'top',
    },
    jornadaLockContainer: {
      marginTop: 8,
      marginBottom: 24,
    },
    jornadaLockCard: {
      padding: 24,
      borderRadius: 20,
      borderWidth: 1,
      alignItems: 'center',
      elevation: 4,
      shadowColor: '#000',
      shadowOffset: { width: 0, height: 2 },
      shadowOpacity: 0.1,
      shadowRadius: 8,
    },
    lockIconCircle: {
      width: 72,
      height: 72,
      borderRadius: 36,
      alignItems: 'center',
      justifyContent: 'center',
      marginBottom: 16,
    },
    lockTitle: {
      fontSize: 20,
      fontWeight: '700',
      letterSpacing: -0.3,
      textAlign: 'center',
      marginBottom: 8,
    },
    lockDesc: {
      fontSize: 15,
      lineHeight: 20,
      textAlign: 'center',
      marginBottom: 20,
      paddingHorizontal: 8,
    },
    lockSummaryBox: {
      width: '100%',
      padding: 14,
      borderRadius: 12,
      gap: 10,
      marginBottom: 22,
    },
    lockSummaryRow: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 10,
    },
    lockSummaryText: {
      fontSize: 14,
      fontWeight: '600',
    },
    marcarEntradaBtn: {
      width: '100%',
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      paddingVertical: 14,
      borderRadius: 14,
      gap: 10,
    },
    marcarEntradaBtnText: {
      fontSize: 16,
      fontWeight: '700',
    },
  });
