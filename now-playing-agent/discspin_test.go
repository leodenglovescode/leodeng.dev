package main

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func discspinFixture(t *testing.T, handler http.HandlerFunc) *discspin {
	t.Helper()
	token := filepath.Join(t.TempDir(), "discspin-token")
	if err := os.WriteFile(token, []byte("test-only-discspin-token"), 0600); err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(handler)
	t.Cleanup(server.Close)
	source := newDiscspin(token)
	source.origin = server.URL
	return source
}

func TestDiscspinMetadataAndAuthenticatedArtwork(t *testing.T) {
	requests := 0
	source := discspinFixture(t, func(w http.ResponseWriter, r *http.Request) {
		requests++
		if r.Header.Get("Authorization") != "Bearer test-only-discspin-token" {
			t.Error("missing bearer token")
		}
		if r.URL.Path == "/v1/playback" {
			fmt.Fprint(w, `{"track":{"album":"Album","number":10,"artist":"Artist","title":"CD Song","durationSeconds":479.97333333333336},"playbackRate":1,"sampledAtUnixSeconds":1796892052.5226212,"positionSeconds":36.710748299319725,"artworkPath":"/v1/artwork","state":"playing"}`)
		} else {
			w.Write([]byte{0xff, 0xd8, 0xff, 0x00})
		}
	})
	current, err := source.NowPlaying(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if !current.Playing || current.DurationMS != 479973 || current.PositionMS != 36711 || !strings.HasPrefix(current.TrackKey, "discspin:10:") {
		t.Fatalf("invalid CD playback: %+v", current)
	}
	cover, err := source.Artwork(context.Background())
	if err != nil || cover == nil || cover.ContentType != "image/jpeg" || requests != 2 {
		t.Fatalf("artwork: %v, %v; requests %d", cover, err, requests)
	}
}

func TestDiscspinPausedAndEmptyDisc(t *testing.T) {
	for _, body := range []string{`{"state":"paused","track":null}`, `{"state":"stopped","track":null}`} {
		t.Run(body, func(t *testing.T) {
			source := discspinFixture(t, func(w http.ResponseWriter, r *http.Request) { fmt.Fprint(w, body) })
			value, err := source.NowPlaying(context.Background())
			if err != nil || value.Playing {
				t.Fatalf("idle disc: %+v, %v", value, err)
			}
		})
	}
}

func TestDiscspinArtworkCannotSendCredentialsElsewhere(t *testing.T) {
	requests := 0
	source := discspinFixture(t, func(w http.ResponseWriter, r *http.Request) { requests++ })
	for _, path := range []string{"https://example.test/v1/artwork", "//example.test/v1/artwork", "/v1/../secret", "/v1/%2e%2e/secret", "/outside"} {
		source.artworkPath = path
		if _, err := source.Artwork(context.Background()); err == nil {
			t.Errorf("accepted unsafe artwork path %q", path)
		}
	}
	if requests != 0 {
		t.Fatalf("unsafe artwork performed %d requests", requests)
	}
}

func TestDiscspinDoesNotFollowRedirectsOrExposeErrorBodies(t *testing.T) {
	for _, status := range []int{http.StatusUnauthorized, http.StatusFound} {
		source := discspinFixture(t, func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Location", "https://example.test/v1/artwork")
			w.WriteHeader(status)
			fmt.Fprint(w, "sensitive error body")
		})
		_, err := source.NowPlaying(context.Background())
		if err == nil || strings.Contains(err.Error(), "sensitive") || strings.Contains(err.Error(), "test-only-discspin-token") {
			t.Fatalf("unsafe error: %v", err)
		}
		if status == 401 && !strings.Contains(err.Error(), "401") {
			t.Fatal("missing token diagnosis")
		}
	}
}

func TestDiscspinTokenMissingDisablesAndPublicTokenIsRejected(t *testing.T) {
	source := newDiscspin(filepath.Join(t.TempDir(), "absent"))
	if value, err := source.NowPlaying(context.Background()); err != nil || value.Playing {
		t.Fatalf("missing token: %+v %v", value, err)
	}
	if err := os.WriteFile(source.tokenFile, []byte("test-only"), 0644); err != nil {
		t.Fatal(err)
	}
	if _, err := source.NowPlaying(context.Background()); err == nil {
		t.Fatal("accepted group/world-readable token")
	}
}

func TestDiscspinRejectsInvalidOrOversizedResponses(t *testing.T) {
	for _, body := range []string{`{"state":"playing"}`, `{"state":"playing","track":{"title":"Bad","durationSeconds":0}}`, "invalid-json", strings.Repeat("x", 65537)} {
		source := discspinFixture(t, func(w http.ResponseWriter, r *http.Request) { fmt.Fprint(w, body) })
		if _, err := source.NowPlaying(context.Background()); err == nil {
			t.Fatal("accepted invalid playback")
		}
	}
	source := discspinFixture(t, func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprint(w, strings.Repeat("x", maximumArtworkBytes+1))
	})
	source.artworkPath = "/v1/artwork"
	if _, err := source.Artwork(context.Background()); err == nil {
		t.Fatal("accepted oversized artwork")
	}
}

func TestMacMusicPrioritizesCDAndUsesMatchingArtwork(t *testing.T) {
	apple := &fakeMusic{current: playback{Playing: true, TrackKey: "music:apple"}, art: &artwork{Bytes: []byte("apple")}}
	cd := &fakeMusic{current: playback{Playing: true, TrackKey: "discspin:cd"}, art: &artwork{Bytes: []byte("cd")}}
	source := &macMusic{apple: apple, cd: cd}
	current, _ := source.NowPlaying(context.Background())
	cover, _ := source.Artwork(context.Background())
	if current.TrackKey != "discspin:cd" || string(cover.Bytes) != "cd" {
		t.Fatal("CD did not take priority")
	}
	cd.current.Playing = false
	current, _ = source.NowPlaying(context.Background())
	cover, _ = source.Artwork(context.Background())
	if current.TrackKey != "music:apple" || string(cover.Bytes) != "apple" {
		t.Fatal("Apple Music fallback failed")
	}
	apple.current.Playing = false
	current, _ = source.NowPlaying(context.Background())
	if current.Playing {
		t.Fatal("both stopped should clear playback")
	}
}

func TestMacMusicFallsBackWhenDiscspinRejectsToken(t *testing.T) {
	cd := discspinFixture(t, func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(http.StatusUnauthorized) })
	source := &macMusic{apple: &fakeMusic{current: playback{Playing: true, TrackKey: "music:apple"}}, cd: cd}
	current, err := source.NowPlaying(context.Background())
	if err != nil || current.TrackKey != "music:apple" {
		t.Fatal("Discspin errors broke Apple Music")
	}
}
