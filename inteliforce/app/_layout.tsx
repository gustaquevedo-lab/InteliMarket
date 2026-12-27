// app/_layout.tsx
import React, { useEffect, useState } from 'react';
import { View, StyleSheet, ActivityIndicator, KeyboardAvoidingView, Platform } from 'react-native';
import { Stack, useRouter, useSegments } from 'expo-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import { useAuth } from '@/hooks/useAuth';
import { initNotifications } from '@/lib/notifications';
import { OfflineBanner } from '@/components/ui/OfflineBanner';
import { registerBackgroundSync } from '@/lib/offline/sync';
import { useTheme } from '@/hooks/useTheme';

const queryClient = new QueryClient({
  defaultOptions: {
    // 'always': sin señal también corren; cada pantalla decide si usa lo guardado o encola.
    mutations: { networkMode: 'always' },
    queries: {
      networkMode: 'always',
      retry: 2,
      staleTime: 1000 * 60 * 2, // 2 minutos
    },
  },
});

export default function RootLayout() {
  const { user, isHydrated, hydrate } = useAuth();
  const { colors: activeColors, isDark } = useTheme();
  const segments = useSegments();
  const router = useRouter();
  const [appReady, setAppReady] = useState(false);

  useEffect(() => {
    async function prepare() {
      await hydrate();
      await registerBackgroundSync();
      setAppReady(true);
      // Sin esperar: usa la red, y sin señal dejaba la app hasta 30 s en la pantalla de carga.
      initNotifications();
    }
    prepare();
  }, [hydrate]);

  // Auth gate navigation
  useEffect(() => {
    if (!appReady || !isHydrated) return;

    const inAuthGroup = segments[0] === '(auth)';

    if (!user) {
      if (!inAuthGroup) {
        router.replace('/(auth)/login');
      }
    } else {
      // Las dos pantallas de inicio son "/": sin mirar el rol, al reabrir la app el vendedor caía en la del merchandiser.
      const grupo = user.rol === 'merchandiser' ? '(merchandiser)' : '(vendedor)';
      if (segments[0] !== grupo) router.replace(`/${grupo}`);
    }
  }, [user, isHydrated, appReady, segments, router]);

  if (!appReady || !isHydrated) {
    return (
      <View style={[styles.loadingContainer, { backgroundColor: activeColors.background }]}>
        <ActivityIndicator size="large" color={activeColors.primary} />
      </View>
    );
  }

  return (
    <SafeAreaProvider>
      <QueryClientProvider client={queryClient}>
        <SafeAreaView style={[styles.safeArea, { backgroundColor: activeColors.background }]} edges={['top']}>
          <StatusBar style={isDark ? 'light' : 'dark'} />
          <OfflineBanner />
          {/* Android ya no achica la ventana al abrir el teclado: sin esto tapa los campos y botones de abajo.
              En iPhone lo resuelve cada pantalla con automaticallyAdjustKeyboardInsets. */}
          <KeyboardAvoidingView style={styles.contenido} behavior="padding" enabled={Platform.OS === 'android'}>
          <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: activeColors.background } }}>
            <Stack.Screen name="(auth)" />
            <Stack.Screen name="(vendedor)" />
            <Stack.Screen name="(merchandiser)" />
          </Stack>
          </KeyboardAvoidingView>
        </SafeAreaView>
      </QueryClientProvider>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#FFFFFF',
  },
  contenido: {
    flex: 1,
  },
  loadingContainer: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    backgroundColor: '#FFFFFF',
  },
});
