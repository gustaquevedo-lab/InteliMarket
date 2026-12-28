// app/(vendedor)/pedido/enviados.tsx — qué pasó con cada pedido tomado en este celular.
import React, { useCallback, useState } from 'react';
import { View, Text, StyleSheet, ScrollView, TouchableOpacity, Alert } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { useTheme } from '@/hooks/useTheme';
import { refrescarCola, useOfflineQueue } from '@/hooks/useOfflineQueue';
import { useAuth } from '@/lib/auth';
import { offlineDb, PedidoLocal } from '@/lib/offline/db';
import { formatDate, formatGS, formatTime } from '@/lib/format';

const OTRAS: Record<string, string> = {
  checkin: 'Llegada a un cliente',
  checkout: 'Cierre de una visita',
  create_incident: 'Incidencia',
  upsert_lot_expiry: 'Vencimiento de lote',
  punch: 'Marcación de jornada',
};

function estadoDe(e: PedidoLocal): { texto: string; variante: 'success' | 'warning' | 'danger' } {
  if (e.status === 'failed') return { texto: 'No entró', variante: 'danger' };
  if (e.status !== 'done') return { texto: 'Por enviar', variante: 'warning' };
  if (e.estado_servidor === 'rechazado') return { texto: 'Sin mercadería', variante: 'danger' };
  return e.estado_servidor === 'pendiente_aprobacion'
    ? { texto: 'Espera aprobación', variante: 'warning' }
    : { texto: 'Enviado', variante: 'success' };
}

export default function MisPedidosScreen() {
  const router = useRouter();
  const { theme } = useTheme();
  const repId = useAuth((s) => s.user?.sales_rep_id ?? '');
  const { pendingCount, failedCount, isSyncing } = useOfflineQueue();
  const [envios, setEnvios] = useState<PedidoLocal[]>([]);

  const cargar = useCallback(() => {
    offlineDb.getEnvios(repId).then(setEnvios);
  }, [repId]);
  // Se vuelve a leer cuando cambia la cola, así el vendedor ve entrar los pedidos.
  useFocusEffect(useCallback(() => cargar(), [cargar, pendingCount, failedCount]));

  const pedidos = envios.filter((e) => e.op_type === 'create_order');
  const enviados = pedidos.filter((e) => e.status === 'done');
  const suma = (l: PedidoLocal[], campo: 'total_local' | 'total_servidor') => l.reduce((s, e) => s + (e[campo] ?? 0), 0);

  const descartar = (e: PedidoLocal) =>
    Alert.alert('¿Borrar del celular?', `${e.titulo ?? OTRAS[e.op_type] ?? 'Operación'} nunca llegó al sistema y se pierde.`, [
      { text: 'Volver', style: 'cancel' },
      { text: 'Borrar', style: 'destructive', onPress: () => offlineDb.descartar(e.id).then(refrescarCola).then(cargar) },
    ]);

  return (
    <View style={[styles.container, { backgroundColor: theme.background }]}>
      <View style={[styles.header, { backgroundColor: theme.card, borderBottomColor: theme.border }]}>
        <TouchableOpacity onPress={() => router.back()} style={{ padding: 6 }} accessibilityLabel="Volver">
          <Ionicons name="arrow-back" size={22} color={theme.text} />
        </TouchableOpacity>
        <Text style={[styles.titulo, { color: theme.text }]}>Mis pedidos</Text>
      </View>
      <ScrollView contentContainerStyle={{ padding: 16, gap: 10 }}>
        <Card style={{ padding: 14 }}>
          <Text style={{ color: theme.text, fontWeight: '600' }}>
            {enviados.length} de {pedidos.length} pedidos llegaron al sistema
          </Text>
          <Text style={{ color: theme.textSecondary, marginTop: 4 }}>
            En el celular {formatGS(suma(enviados, 'total_local'))} · En el sistema {formatGS(suma(enviados, 'total_servidor'))}
          </Text>
        </Card>
        {failedCount > 0 && (
          <Button
            title="Reintentar los que no entraron"
            loading={isSyncing}
            onPress={() => offlineDb.reintentarFallidos(repId).then(refrescarCola).then(cargar)}
          />
        )}
        {envios.map((e) => {
          const estado = estadoDe(e);
          const fecha = new Date(e.created_at);
          const distinto = e.status === 'done' && e.total_servidor !== e.total_local;
          return (
            <Card key={e.id} style={{ padding: 14 }}>
              <View style={styles.fila}>
                <Text style={{ color: theme.text, fontWeight: '600', flex: 1 }}>{e.titulo ?? OTRAS[e.op_type] ?? 'Operación'}</Text>
                <Badge label={estado.texto} variant={estado.variante} />
              </View>
              <View style={styles.fila}>
                <Text style={{ color: theme.textSecondary, flex: 1 }}>
                  {[e.numero, `${formatDate(fecha)} ${formatTime(fecha)}`].filter(Boolean).join(' · ')}
                </Text>
                {e.total_local != null && (
                  <Text style={{ color: theme.text, fontWeight: '700' }}>{formatGS(e.total_servidor ?? e.total_local)}</Text>
                )}
              </View>
              {distinto && (
                <Text style={{ color: theme.warning, marginTop: 6 }}>En el celular daba {formatGS(e.total_local)}.</Text>
              )}
              {e.status === 'done' && !!e.last_error && (
                <Text style={{ color: theme.warning, marginTop: 6 }}>{e.last_error}.</Text>
              )}
              {e.status === 'failed' && (
                <View style={[styles.fila, { alignItems: 'flex-start' }]}>
                  <Text style={{ color: theme.danger, flex: 1 }}>{e.last_error}</Text>
                  <TouchableOpacity onPress={() => descartar(e)} style={{ padding: 6 }} accessibilityLabel="Borrar del celular">
                    <Ionicons name="trash-outline" size={20} color={theme.danger} />
                  </TouchableOpacity>
                </View>
              )}
            </Card>
          );
        })}
        {envios.length === 0 && (
          <Text style={{ color: theme.textMuted, textAlign: 'center', marginTop: 32 }}>Todavía no tomaste pedidos en este celular.</Text>
        )}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  header: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 16, paddingVertical: 12, borderBottomWidth: 1 },
  titulo: { fontSize: 16, fontWeight: '700' },
  fila: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 4 },
});
