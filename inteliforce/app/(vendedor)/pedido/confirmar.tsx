import React, { useState, useMemo } from 'react';
import {
  View,
  Text,
  StyleSheet,
  ScrollView,
  TouchableOpacity,
  Alert,
} from 'react-native';
import { useRouter } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { CartItem } from '@/components/pedido/CartItem';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { useLocation } from '@/hooks/useLocation';
import { useVisit } from '@/hooks/useVisit';
import { enviarPedido } from '@/hooks/useOfflineQueue';
import { usePedidoActual } from '@/hooks/usePedidoActual';
import { useTheme } from '@/hooks/useTheme';
import { mensajeDe } from '@/lib/api';
import { offlineDb } from '@/lib/offline/db';
import { formatGS } from '@/lib/format';
import { haptic } from '@/lib/haptics';

type Condicion = 'contado' | 'credito';
// La primera de cada condición es la habitual.
const FORMAS: Record<Condicion, [string, string][]> = {
  contado: [['efectivo', 'Efectivo'], ['cheque_dia', 'Cheque al día']],
  credito: [['factura_firmada', 'Factura firmada'], ['cheque_plazo', 'Cheque a plazo']],
};

function Opciones<T extends string | number>({ valor, opciones, onElegir }: {
  valor: T;
  opciones: [T, string][];
  onElegir: (v: T) => void;
}) {
  const { theme, isDark } = useTheme();
  return (
    <View style={styles.condicionRow}>
      {opciones.map(([v, nombre]) => {
        const elegida = v === valor;
        return (
          <TouchableOpacity
            key={v}
            accessibilityRole="radio"
            accessibilityState={{ checked: elegida }}
            activeOpacity={0.8}
            onPress={() => onElegir(v)}
            style={[
              styles.condicionBtn,
              {
                backgroundColor: elegida ? (isDark ? '#004B1E' : '#E8F5E9') : isDark ? theme.cardLow : '#FFFFFF',
                borderColor: elegida ? theme.primary : theme.border,
              },
            ]}
          >
            <Text style={[styles.condicionText, { color: elegida ? theme.primary : theme.textSecondary }, elegida && { fontWeight: '700' }]}>
              {nombre}
            </Text>
          </TouchableOpacity>
        );
      })}
    </View>
  );
}

export default function ConfirmarPedidoScreen() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { theme, isDark } = useTheme();
  const { customerName, tipo, endVisit, updateCartQty, removeFromCart, setActividad, pedidoConfirmado } = useVisit();
  const { cart, customerId, lineas, bonificadas, totales, actividades, usadas, creditoHabilitado, plazoCliente } = usePedidoActual();
  const simulacion = tipo === 'simulacion';

  const [condicion, setCondicion] = useState<Condicion>('contado');
  const [forma, setForma] = useState(FORMAS.contado[0][0]);
  const [plazo, setPlazo] = useState<number | null>(null);
  const plazos = [...new Set([8, 15, 30, plazoCliente])].sort((a, b) => a - b);
  const [observaciones, setObservaciones] = useState('');
  const [verTodas, setVerTodas] = useState(false);
  const [loading, setLoading] = useState(false);
  const { posicionActual } = useLocation();

  // Actividades vigentes que alcanzan a algún producto del pedido. Las elige el vendedor: son acuerdos
  // con clientes o canales puntuales y no corresponden a cualquiera.
  const opciones = useMemo(
    () =>
      actividades
        .map((a) => {
          const items = cart.filter((i) => a.producto_ids.includes(i.productId));
          const lleva = items.reduce((s, i) => s + i.cantidad, 0);
          const metas = a.tramos.filter((t) => t.desde != null).map((t) => Number(t.desde));
          const meta = metas.length ? Math.min(...metas) : 0;
          return {
            id: a.id,
            nombre: a.nombre || 'Actividad',
            productIds: items.map((i) => i.productId),
            faltan: Math.max(0, meta - lleva),
            elegida: items.some((i) => i.actividad_id === a.id),
            usada: usadas.some((u) => u.id === a.id),
          };
        })
        .filter((o) => o.productIds.length > 0)
        .sort((x, y) => Number(y.elegida) - Number(x.elegida) || x.faltan - y.faltan || x.nombre.localeCompare(y.nombre)),
    [actividades, usadas, cart]
  );
  const visibles = verTodas ? opciones : opciones.filter((o) => o.usada || o.elegida);

  const renglones = [
    { nombre: 'Descuento por actividades', monto: -totales.descuento, color: '#10B981' },
    { nombre: 'Gravadas 10 %', monto: totales.gravada10 },
    { nombre: 'IVA 10 %', monto: totales.iva10, color: '#38BDF8' },
    { nombre: 'Gravadas 5 %', monto: totales.gravada5 },
    { nombre: 'IVA 5 %', monto: totales.iva5, color: '#38BDF8' },
    { nombre: 'Exentas', monto: totales.exenta },
  ].filter((r) => r.monto !== 0);

  // Dentro de la visita vuelve a ella; un pedido suelto termina en la lista de pedidos.
  const volver = () => {
    if (tipo === 'simulacion') router.replace('/(vendedor)');
    else if (tipo === 'pedido') router.replace('/(vendedor)/pedido/enviados');
    else if (router.canGoBack()) router.back();
    else router.replace('/(vendedor)');
  };

  const handleSubmitOrder = async () => {
    if (cart.length === 0) {
      Alert.alert('Carrito vacío', 'No hay productos en el pedido para confirmar.');
      return;
    }
    if (simulacion) {
      endVisit();
      Alert.alert('Simulación terminada', `El pedido hubiera sido de ${formatGS(totales.total)}. No se envió nada.`, [
        { text: 'Aceptar', onPress: volver },
      ]);
      return;
    }
    if (!customerId) {
      Alert.alert('Sin cliente', 'Volvé a la ruta y elegí el cliente del pedido.');
      return;
    }

    setLoading(true);
    // Solo informa dónde se tomó: sin GPS el pedido sale igual.
    const gps = await Promise.race([
      posicionActual().catch(() => null),
      new Promise<null>((listo) => setTimeout(() => listo(null), 5000)),
    ]);
    const payload = {
      customer_id: customerId,
      condicion,
      forma_pago: forma,
      // Sin elegir, vale el plazo registrado del cliente en el sistema.
      plazo_dias: condicion === 'credito' && plazo ? plazo : undefined,
      items: [
        ...lineas.map((l) => ({
          product_id: l.productId,
          cantidad: l.cantidad,
          precio_unitario: l.precio_unitario,
          descuento_unitario: l.resultado.descuento_unitario,
          actividad_id: l.resultado.actividad_id ?? l.actividad_id ?? null,
          iva_tasa: l.iva_tasa,
        })),
        ...bonificadas.map((b) => ({
          product_id: b.product_id,
          cantidad: b.cantidad,
          precio_unitario: 0,
          actividad_id: b.actividad_id,
          bonificada: true,
        })),
      ],
      observaciones: observaciones.trim() || undefined,
      lat: gps?.latitude,
      lng: gps?.longitude,
      accuracy: gps?.accuracy,
      // El mismo código en cada reenvío: el servidor nunca carga dos veces el mismo pedido.
      client_op_id: `ord_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`,
    };

    try {
      const envio = await enviarPedido(payload, customerName || 'Cliente', totales.total);
      if (envio.status === 'failed') {
        // El vendedor está con el cliente: que lo corrija ahora, con el pedido todavía cargado.
        await offlineDb.descartar(envio.id);
        haptic.error();
        Alert.alert('El pedido no entró', envio.last_error || 'El servidor lo rechazó.');
        return;
      }
      if (tipo === 'visita') pedidoConfirmado();
      else endVisit();
      if (envio.status !== 'done') {
        haptic.medium();
        Alert.alert(
          'Pedido guardado sin señal',
          `Total ${formatGS(totales.total)}. Se envía solo cuando vuelva la conexión. Mirá cómo quedó en "Mis pedidos".`,
          [{ text: 'Entendido', onPress: volver }]
        );
        return;
      }
      haptic.success();
      const renglones = [`Pedido ${envio.numero}`, `Total ${formatGS(envio.total_servidor)}`];
      if (envio.total_servidor !== totales.total) renglones.push(`Atención: en el celular daba ${formatGS(totales.total)}.`);
      const retenido = envio.estado_servidor === 'pendiente_aprobacion';
      if (retenido) renglones.push(`Espera aprobación, todavía no se carga. ${envio.last_error ?? ''}`.trim());
      else if (envio.last_error) renglones.push(`${envio.last_error}.`);
      const sinNada = envio.estado_servidor === 'rechazado';
      Alert.alert(sinNada ? 'Sin mercadería' : retenido ? 'Pedido retenido' : 'Pedido enviado', renglones.join('\n'), [{ text: 'Aceptar', onPress: volver }]);
    } catch (err) {
      haptic.error();
      Alert.alert('No se pudo guardar el pedido', mensajeDe(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <View style={[styles.container, { backgroundColor: theme.background }]}>
      {/* Top Header */}
      <View style={[styles.headerBar, { backgroundColor: theme.card, borderBottomColor: theme.border }]}>
        <TouchableOpacity onPress={() => router.back()} style={styles.backBtn} activeOpacity={0.7}>
          <Ionicons name="arrow-back" size={22} color={theme.text} />
        </TouchableOpacity>
        <View>
          <Text style={[styles.headerTitle, { color: theme.text }]}>Resumen del Pedido</Text>
          <Text style={[styles.headerSubtitle, { color: theme.textSecondary }]}>{customerName || 'Cliente'}</Text>
        </View>
      </View>

      <ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" automaticallyAdjustKeyboardInsets
        contentContainerStyle={[styles.scrollContent, { paddingBottom: insets.bottom + 32 }]}
        showsVerticalScrollIndicator={false}
      >
        <Card style={styles.sectionCard}>
          <Text style={[styles.sectionTitle, { color: theme.text }]}>Condición de venta</Text>
          <Opciones
            valor={condicion}
            opciones={creditoHabilitado ? [['contado', 'Contado'], ['credito', 'Crédito']] : [['contado', 'Contado']]}
            onElegir={(c) => {
              setCondicion(c);
              setForma(FORMAS[c][0][0]);
            }}
          />
          {customerId && !creditoHabilitado && (
            <Text style={[styles.aviso, { color: theme.textSecondary }]}>Este cliente no está habilitado para comprar a crédito.</Text>
          )}
          {condicion === 'credito' && (
            <>
              <Text style={[styles.subtitulo, { color: theme.textSecondary }]}>Plazo</Text>
              <Opciones valor={plazo ?? plazoCliente} opciones={plazos.map((d) => [d, `${d} días`])} onElegir={setPlazo} />
              {(plazo ?? plazoCliente) > plazoCliente && (
                <Text style={[styles.aviso, { color: theme.warning }]}>
                  El cliente tiene {plazoCliente} días: el pedido va a esperar aprobación.
                </Text>
              )}
            </>
          )}
          <Text style={[styles.subtitulo, { color: theme.textSecondary }]}>Paga con</Text>
          <Opciones valor={forma} opciones={FORMAS[condicion]} onElegir={setForma} />
        </Card>

        {/* Lista de Ítems */}
        <View style={styles.itemsHeader}>
          <Text style={[styles.sectionTitle, { color: theme.text }]}>Productos Seleccionados ({cart.length})</Text>
        </View>

        {lineas.map((l) => (
          <CartItem
            key={l.productId}
            item={l}
            descuentoUnitario={l.resultado.descuento_unitario}
            actividadNombre={l.resultado.nombre_actividad}
            onCantidad={(n) => updateCartQty(l.productId, n)}
            onRemove={() => removeFromCart(l.productId)}
          />
        ))}

        {bonificadas.map((b, idx) => (
          <CartItem
            key={`boni_${b.product_id}_${idx}`}
            item={{ nombre: b.nombre, precio_unitario: 0, cantidad: b.cantidad }}
            isBonificado={true}
            actividadNombre={b.actividad}
          />
        ))}

        {/* Actividades: las elige el vendedor */}
        {opciones.length > 0 && (
          <Card style={styles.sectionCard}>
            <Text style={[styles.sectionTitle, { color: theme.text }]}>Actividades para este pedido</Text>
            <Text style={{ color: theme.textSecondary, fontSize: 13 }}>
              {verTodas
                ? 'Son acuerdos con clientes o canales puntuales: elegí solo la que corresponde.'
                : visibles.length > 0
                  ? 'Las que este cliente ya usó en los últimos 60 días.'
                  : 'Este cliente no usó ninguna de las que alcanzan a estos productos.'}
            </Text>
            {visibles.map((o) => (
              <TouchableOpacity
                key={o.id}
                style={{ flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 12, minHeight: 48 }}
                onPress={() => {
                  haptic.light();
                  const propias = cart.filter((i) => i.actividad_id === o.id).map((i) => i.productId);
                  setActividad(o.elegida ? propias : o.productIds, o.elegida ? null : o.id);
                }}
                activeOpacity={0.7}
                accessibilityRole="checkbox"
                accessibilityState={{ checked: o.elegida }}
              >
                <Ionicons
                  name={o.elegida ? 'checkbox' : 'square-outline'}
                  size={22}
                  color={o.elegida ? theme.primary : theme.textSecondary}
                />
                <View style={{ flex: 1 }}>
                  <Text style={{ color: theme.text, fontWeight: o.elegida ? '800' : '600' }}>{o.nombre}</Text>
                  {o.faltan > 0 && (
                    <Text style={{ color: theme.textSecondary, fontSize: 13 }}>
                      Faltan {o.faltan} unidades para alcanzarla
                    </Text>
                  )}
                </View>
              </TouchableOpacity>
            ))}
            {(verTodas || visibles.length < opciones.length) && (
              <TouchableOpacity
                style={{ minHeight: 44, justifyContent: 'center' }}
                onPress={() => setVerTodas(!verTodas)}
                accessibilityRole="button"
              >
                <Text style={{ color: theme.primary, fontSize: 15, fontWeight: '700' }}>
                  {verTodas ? 'Ver solo las de este cliente' : `Ver las ${opciones.length} que alcanzan a estos productos`}
                </Text>
              </TouchableOpacity>
            )}
          </Card>
        )}

        {/* Observaciones */}
        <Card style={styles.sectionCard}>
          <Input
            label="Observaciones del pedido (opcional)"
            placeholder="Instrucciones de entrega, notas para facturación..."
            value={observaciones}
            onChangeText={setObservaciones}
            multiline
            numberOfLines={2}
          />
        </Card>

        {/* Total y Resumen de Precios */}
        <Card
          style={[
            styles.totalCard,
            {
              backgroundColor: isDark ? '#1E293B' : '#0F1F3D',
              borderColor: isDark ? '#334155' : 'transparent',
              borderWidth: isDark ? 1 : 0,
            },
          ]}
        >
          {renglones.map((r) => (
            <View key={r.nombre} style={styles.breakdownRow}>
              <Text style={[styles.breakdownLabel, { color: r.color ?? (isDark ? '#94A3B8' : '#CBD5E1') }]}>{r.nombre}</Text>
              <Text style={[styles.breakdownVal, { color: r.color ?? '#FFFFFF' }]}>{formatGS(r.monto)}</Text>
            </View>
          ))}
          <View style={[styles.totalDivider, { backgroundColor: isDark ? '#334155' : 'rgba(255,255,255,0.1)' }]} />
          <View style={styles.totalRow}>
            <Text style={styles.totalLabel}>Total a Pagar</Text>
            <Text style={[styles.totalAmount, { color: '#4ADE80' }]}>{formatGS(totales.total)}</Text>
          </View>
          <Text style={styles.ivaDisclaimer}>Importe en Guaraníes con IVA incluido</Text>
        </Card>

        {/* Botón Submit */}
        <Button
          title={simulacion ? 'Terminar simulación (no se envía)' : `Confirmar Pedido • ${formatGS(totales.total)}`}
          onPress={handleSubmitOrder}
          loading={loading}
          size="lg"
          variant="primary"
          style={styles.submitBtn}
          icon={<Ionicons name="checkmark-circle" size={20} color={isDark ? '#002109' : '#FFFFFF'} />}
        />
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  headerBar: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: 16,
    paddingVertical: 12,
    borderBottomWidth: 1,
  },
  backBtn: {
    padding: 6,
    marginRight: 8,
  },
  headerTitle: {
    fontSize: 16,
    fontWeight: '700',
  },
  headerSubtitle: {
    fontSize: 13,
    marginTop: 1,
  },
  scrollContent: {
    padding: 16,
    paddingBottom: 40,
  },
  sectionCard: {
    padding: 14,
    marginBottom: 12,
  },
  sectionTitle: {
    fontSize: 15,
    fontWeight: '700',
    marginBottom: 10,
  },
  subtitulo: { fontSize: 13, marginTop: 14 },
  aviso: { fontSize: 13, marginTop: 8 },
  condicionRow: {
    flexDirection: 'row',
    gap: 10,
  },
  condicionBtn: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 12,
    borderRadius: 10,
    borderWidth: 1.5,
    gap: 8,
  },
  condicionText: {
    fontSize: 14,
    fontWeight: '600',
  },
  itemsHeader: {
    marginBottom: 6,
    marginTop: 4,
  },
  totalCard: {
    borderRadius: 16,
    padding: 18,
    marginTop: 8,
  },
  breakdownRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: 6,
  },
  breakdownLabel: {
    fontSize: 14,
    fontWeight: '500',
  },
  breakdownVal: {
    fontSize: 15,
    fontWeight: '600',
  },
  totalDivider: {
    height: 1,
    marginVertical: 10,
  },
  totalRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  totalLabel: {
    fontSize: 16,
    fontWeight: '600',
    color: '#94A3B8',
  },
  totalAmount: {
    fontSize: 22,
    fontWeight: '700',
  },
  ivaDisclaimer: {
    fontSize: 12,
    color: '#94A3B8',
    marginTop: 6,
    textAlign: 'right',
  },
  submitBtn: {
    marginTop: 18,
  },
});
