CXX ?= g++
CXXFLAGS = -O3 -std=c++17 -Wall -Wextra -Wpedantic -pthread
OPENCV_CFLAGS := $(shell pkg-config --cflags opencv4)
OPENCV_LIBS := $(shell pkg-config --libs opencv4)

sobel: main.cpp verify.cpp build/pipeline.o pipeline.hpp Makefile
	$(CXX) $(CXXFLAGS) $(OPENCV_CFLAGS) -DBUILD_FLAGS='"$(CXXFLAGS)"' main.cpp verify.cpp build/pipeline.o -o $@ $(OPENCV_LIBS)

# Save GCC's vectorizer messages from the object actually linked into sobel.
# Writing diagnostics to stderr keeps each build's report separate.
build/pipeline.o: pipeline.cpp pipeline.hpp Makefile
	mkdir -p build
	LC_ALL=C $(CXX) $(CXXFLAGS) $(OPENCV_CFLAGS) -fopt-info-vec-all -c pipeline.cpp -o $@ 2>build/vectorization.txt || { cat build/vectorization.txt >&2; exit 1; }
