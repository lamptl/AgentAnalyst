const path = require('path');

module.exports = {
  content: [
    path.join(__dirname, '../../scraper_agent/scraper_agent/web/index.html'),
    path.join(__dirname, '../../analyst_agent/analyst_agent/web/index.html'),
    path.join(__dirname, '../agent_ai/web/*.js'),
  ],
  theme: {extend: {}},
  plugins: [],
};
