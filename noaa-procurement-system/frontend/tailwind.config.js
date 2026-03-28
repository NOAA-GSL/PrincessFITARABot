/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        noaa: {
          blue: '#003087',
          lightblue: '#0085CA',
          navy: '#001E44',
        },
      },
    },
  },
  plugins: [],
}
